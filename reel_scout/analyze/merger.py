from __future__ import annotations

import json
import sqlite3
from typing import Any, Dict, Optional

from .. import config, db, validity
from ..llm import get_llm
from . import audio_summary

_MERGE_PROMPT_TEMPLATE = """You are analyzing a short-form video. Based on the transcript and visual descriptions below, produce a structured JSON analysis.

## Video Metadata
- Title: {title}
- Platform: {platform}
- Duration: {duration_sec}s
- Uploader: {uploader}

## Transcript
{transcript}

## Visual Descriptions (keyframes)
{vision_descriptions}

## Audio Events
{audio_events}

## On-screen Text (burned-in captions, L3.5)
{onscreen_text}

## Cut Rhythm (measured)
{cut_rhythm}

## Output Format (JSON only, no markdown)
{{
  "summary": "1-2 sentence summary of the video content",
  "topics": ["topic1", "topic2"],
  "timeline": [
    {{"timestamp": "<start>-<end>s", "event": "<what actually happens in this segment, specific to this video>"}}
  ],
  "hook": {{
    "opening_type": "question|statement|visual|music|none",
    "opening_text": "first few words or description",
    "cta_type": "follow|like|comment|link|visit|none",
    "cta_text": "CTA text if any"
  }},
  "style": {{
    "format": "talking_head|montage|tutorial|reaction|skit|vlog|slideshow",
    "pacing": "fast|medium|slow",
    "has_captions": true/false,
    "has_background_music": true/false,
    "text_overlay_count": 0
  }},
  "engagement_signals": {{
    "face_visible": true/false,
    "face_count": 0,
    "emotion": "enthusiastic|calm|serious|humorous|neutral",
    "spoken_language": "language code",
    "subtitle_language": "language code or empty"
  }},
  "content_type": "educational|entertainment|promotional|review|story|news",
  "content_structure": "hook-body-cta|problem-solution|listicle|story-arc|raw-moment"
}}

IMPORTANT — content_structure: classify the video's overall structural template.
  - "hook-body-cta": grabs attention, delivers content, ends with a call to action.
  - "problem-solution": names a pain point then resolves it.
  - "listicle": enumerated points / steps / tips ("3 ways to…", "top 5…").
  - "story-arc": a narrative with setup → tension → payoff.
  - "raw-moment": an unstructured clip / candid moment with no deliberate arc.
  Pick the single best fit.

IMPORTANT — cta_type: read the LAST transcript segments and final frames before deciding. If the video closes by urging a real-world action — visit a shop, go try/eat somewhere, go check it out (e.g. "快去試試看", "大家快去吃", "就在XX路上") — set "cta_type": "visit" and copy the phrase into cta_text. follow/like/comment/link are ONLY for on-platform engagement. Use "none" ONLY when there is genuinely no closing call to action at all. Do not default to "none" for offline/visit CTAs.

The timeline should capture the narrative arc: how the video progresses from hook to main content to conclusion/CTA. Use approximate time ranges.

Return ONLY valid JSON, no explanation."""


#: Event strings the schema block used to carry as a worked example. The model
#: copied them back verbatim for 94 of the first 96 clips analyzed -- it adapted
#: the timestamps but not the prose, because unlike every other field in that
#: block ("question|statement|visual|...", "1-2 sentence summary of...") these
#: read like plausible values rather than a specification. Changing the example
#: to a specification is the fix; this list is the tripwire that proves it held.
_TIMELINE_TEMPLATE_EVENTS = frozenset({
    "hook/opening description",
    "main content description",
    "cta or closing",
})


def strip_template_timeline(timeline):
    """Drop timeline entries whose event is the schema example echoed back.

    Returns (kept, dropped_count). An echoed entry is worse than a missing one:
    `scorer.py` names the timeline as evidence for BOTH `hook_strength`
    ("signal: timeline 0-3s") and `structure` ("signal: timeline narrative
    arc"), so a constant masquerading as analysis scores every clip against the
    same invented three-beat arc -- and the viewer renders it to the reader as
    if it were a finding.
    """
    if not isinstance(timeline, list):
        return [], 0
    kept = []
    dropped = 0
    for item in timeline:
        if isinstance(item, dict) and \
                (item.get("event") or "").strip().lower() in _TIMELINE_TEMPLATE_EVENTS:
            dropped += 1
            continue
        kept.append(item)
    return kept, dropped


_MEASURED_FIELDS = ("cuts_per_minute", "shot_count", "avg_shot_sec",
                    "audio_energy", "audio_bpm")


def _measured_from_metrics(sm) -> dict:
    """§4E measured pacing signals as a dict, dropping None fields; {} when there
    is no shot_metrics row."""
    if sm is None:
        return {}
    return {k: sm[k] for k in _MEASURED_FIELDS if sm[k] is not None}


def _measured(conn: sqlite3.Connection, video_id: str) -> dict:
    """Shot metrics plus the flash-run view of the stored shot table.

    The shot table partitions the clip, so its last span ends at the clip's
    duration; nothing else has to be looked up. Clips measured before the
    table existed simply get no segment fields.
    """
    from ..shots import segment_summary
    measured = _measured_from_metrics(db.get_shot_metrics(conn, video_id))
    if measured:
        spans = [(r["start_sec"], r["end_sec"]) for r in db.get_shots(conn, video_id)]
        if spans:
            measured.update(segment_summary(spans, spans[-1][1]))
    return measured


def _cut_rhythm_text(measured: dict) -> str:
    """The merge prompt's view of the measured cut rhythm.

    Keyframes sample a flash run at one or two frames, so without this the
    model narrates a 0.4-second strobe as an ordinary transition, or misses it.
    """
    if not measured:
        return "(not measured)"
    lines = []
    if measured.get("shot_count") is not None:
        lines.append("- %s shots, %s cuts/min" % (
            measured["shot_count"], measured.get("cuts_per_minute")))
    runs = measured.get("flash_runs") or []
    if runs:
        lines.append("- flash runs (strobe / flash montage / stop-motion: many "
                     "sub-%gs shots read as one beat):" % config.MICRO_SHOT_SEC)
        lines.extend("  - %.1f-%.1fs: %d shots" % (s, e, n) for s, e, n in runs)
    return "\n".join(lines) or "(not measured)"


def pacing_label(cuts_per_minute: Optional[float]) -> Optional[str]:
    """`fast|medium|slow` for a measured cut rate; None when there is none."""
    if cuts_per_minute is None:
        return None
    if cuts_per_minute < config.PACING_SLOW_BELOW_CPM:
        return "slow"
    if cuts_per_minute >= config.PACING_FAST_FROM_CPM:
        return "fast"
    return "medium"


def apply_measured_pacing(data: Dict[str, Any]) -> bool:
    """Overwrite `style.pacing` with the label the measured cut rate gives.

    The merge LLM writes `style.pacing` without the measurement in front of it,
    and what it writes is then mirrored into the `style_pacing` column that
    `patterns`, `track` and `stats` aggregate on -- `track` tells the user
    "top performers pace X; yours reads Y" from it. Across 220 clips the LLM
    label did not follow the cut rate at all (see config.PACING_*), so a
    measured clip takes the measured label. The LLM's word is kept beside it
    as `pacing_llm` when the two disagree, rather than thrown away.

    Returns True when `data` changed. No measurement, no change.
    """
    label = pacing_label((data.get("measured") or {}).get("cuts_per_minute"))
    if label is None:
        return False
    style = data.get("style")
    if not isinstance(style, dict):
        style = {}
        data["style"] = style
    if style.get("pacing") == label and style.get("pacing_source") == "measured":
        return False
    prior = style.get("pacing")
    if prior and prior != label and style.get("pacing_source") != "measured":
        style["pacing_llm"] = prior
    style["pacing"] = label
    style["pacing_source"] = "measured"
    return True


def backfill_measured(conn: sqlite3.Connection, video_id: str) -> None:
    """Fold measured metrics into an EXISTING analysis when the merge step is
    skipped (re-analyzing a video whose analysis predates §4E). Without this a
    fresh Step 3.5 stores shot_metrics the scorer never sees — it only reads
    full_json.measured, and merge_analysis doesn't re-run for analyzed videos."""
    analysis = db.get_analysis(conn, video_id)
    if analysis is None:
        return
    measured = _measured(conn, video_id)
    if not measured:
        return
    try:
        data = json.loads(analysis["full_json"] or "{}")
    except (ValueError, TypeError):
        return
    if not isinstance(data.get("style"), dict):
        # Older blobs may carry style only in its own column; start from that so
        # relabelling pacing does not drop the rest of it.
        try:
            data["style"] = json.loads(analysis["style_json"] or "{}")
        except (ValueError, TypeError):
            data["style"] = {}
    changed = data.get("measured") != measured
    data["measured"] = measured
    changed = apply_measured_pacing(data) or changed
    if not changed:
        return  # already current — don't rewrite
    db.save_analysis(
        conn, video_id,
        summary=analysis["summary"] or "",
        topics_json=analysis["topics_json"] or "[]",
        hooks_json=analysis["hooks_json"] or "{}",
        style_json=json.dumps(data.get("style") or {}, ensure_ascii=False),
        engagement_signals_json=analysis["engagement_signals_json"] or "{}",
        full_json=json.dumps(data, ensure_ascii=False),
    )


def _parse_merge_json(text: str) -> Dict[str, Any]:
    """The merge reply as a dict. Raises json.JSONDecodeError when it is broken.

    Prose around the object is tolerated (the outermost {...} is used). A reply
    with no object in it, or whose JSON is not an object, is broken too -- it
    used to be stored as ``{"summary": <raw reply>, "error": ...}``, and the
    commonest way to get one is a reply cut off at MERGE_MAX_TOKENS before its
    first closing brace: exactly the case the retry exists for, never retried,
    and then skipped as "already done" on every later run. An object that holds
    no analysis (`{}`, `{"error": ...}`) went the same way.
    """
    try:
        data = json.loads(text)
    except json.JSONDecodeError:
        import re
        m = re.search(r"\{[\s\S]*\}", text)
        if not m:
            raise json.JSONDecodeError("no JSON object in reply", text, 0)
        data = json.loads(m.group())
    defect = validity.analysis_defect(data)
    if defect:
        raise json.JSONDecodeError("no analysis in the reply: %s" % defect, text, 0)
    return data


def merge_analysis(
    conn: sqlite3.Connection,
    video_id: str,
) -> None:
    video = db.get_video(conn, video_id)
    transcript = db.get_transcript(conn, video_id)
    keyframes = db.get_keyframes(conn, video_id)

    # Gather vision descriptions
    vision_texts = []
    for kf in keyframes:
        cur = conn.execute(
            "SELECT * FROM vision_descriptions WHERE keyframe_id = ?",
            (kf["id"],),
        )
        vd = cur.fetchone()
        if vd:
            vision_texts.append(
                f"[{kf['timestamp_sec']:.1f}s] {vd['description']}"
            )

    # Build transcript with speaker labels if available
    # Three real states, not two: no row, a row with words, and a row whose ASR
    # found nothing. The last one used to fall through the `if transcript:`
    # branch and hand the prompt an empty string, so the model saw a "##
    # Transcript" heading with nothing under it -- indistinguishable from a
    # section that failed to render. It has no way to tell "nobody spoke" from
    # "the words are missing", and a clip whose only text is a title card gets
    # its opening classified as something that was said.
    if transcript and (transcript["text_full"] or "").strip():
        import json as _json
        segs = _json.loads(transcript["segments_json"] or "[]")
        if segs and segs[0].get("speaker"):
            transcript_text = "\n".join(
                "[%s] %s" % (s.get("speaker", ""), s.get("text", ""))
                for s in segs
            )
        else:
            transcript_text = transcript["text_full"]
    else:
        transcript_text = "(no transcript)"
    vision_text = "\n".join(vision_texts) if vision_texts else "(no vision data)"

    # Gather audio events. Summarised, not dumped: the detector emits one row
    # per second of runtime, so a long clip contributed thousands of identical
    # `speech: Speech (82%)` lines and crowded the transcript out of the window.
    # See analyze/audio_summary.
    audio_events = db.get_audio_events(conn, video_id)
    audio_text = audio_summary.summarize(
        audio_events,
        video["duration_sec"] or 0.0,
        max_events=config.AUDIO_MERGE_MAX_EVENTS,
    )

    # On-screen text (§4F, L3.5): burned-in captions read by the VLM/OCR, with
    # timestamps — carries the message for low-dialogue / pure-visual reels.
    ocr_rows = db.get_ocr_captions(conn, video_id)
    if ocr_rows:
        onscreen_text = "\n".join(
            "[%.1fs] %s" % (o["timestamp_sec"] or 0.0, o["text"]) for o in ocr_rows
        )
    else:
        onscreen_text = "(no on-screen text detected)"

    prompt = _MERGE_PROMPT_TEMPLATE.format(
        title=video["title"] or "(untitled)",
        platform=video["platform"],
        duration_sec=video["duration_sec"] or 0,
        uploader=video["uploader"] or "(unknown)",
        transcript=transcript_text,
        vision_descriptions=vision_text,
        audio_events=audio_text,
        onscreen_text=onscreen_text,
        cut_rhythm=_cut_rhythm_text(_measured(conn, video_id)),
    )

    llm = get_llm()
    # One retry on malformed JSON. The model is sampled (temperature 0.1, no
    # seed), so a stray unescaped quote is rarely repeated: XdtaUmr3j6g failed
    # merge with "Expecting ',' delimiter" in the 2026-10-02 overnight run while
    # the 69 clips around it parsed. Before this, one bad sample discarded the
    # whole clip -- transcript, keyframes, vision and OCR were all already
    # stored, and the clip sat at `transcribed` with no analysis or score.
    attempts = 2
    for attempt in range(1, attempts + 1):
        result_json = llm.complete(
            prompt, max_tokens=config.MERGE_MAX_TOKENS, temperature=0.1
        )
        try:
            data = _parse_merge_json(result_json)
            break
        except json.JSONDecodeError as exc:
            lo = max(0, exc.pos - 60)
            print("    ! merge reply unusable (attempt %d/%d): %s -- near %r"
                  % (attempt, attempts, exc.msg, result_json[lo:exc.pos + 20]))
            if attempt == attempts:
                raise

    # Refuse to store the schema example as if it were analysis. Silently
    # keeping it is what let a constant sit in 94 of 96 clips for seven weeks
    # while two score dimensions cited it as evidence.
    _tl, _dropped = strip_template_timeline(data.get("timeline"))
    if _dropped:
        data["timeline"] = _tl
        print("    ! dropped %d template timeline entr%s (model echoed the "
              "schema example)" % (_dropped, "y" if _dropped == 1 else "ies"))

    # §4E: fold measured pacing signals (cuts/min, shot count, audio energy/BPM)
    # into the analysis blob so the scorer reasons on evidence, not LLM vibes.
    # Only present when Step 3.5 measured them; None values are dropped.
    measured = _measured(conn, video_id)
    if measured:
        data["measured"] = measured
        apply_measured_pacing(data)

    db.save_analysis(
        conn, video_id,
        summary=data.get("summary", ""),
        topics_json=json.dumps(data.get("topics", []), ensure_ascii=False),
        hooks_json=json.dumps(data.get("hook", {}), ensure_ascii=False),
        style_json=json.dumps(data.get("style", {}), ensure_ascii=False),
        engagement_signals_json=json.dumps(
            data.get("engagement_signals", {}), ensure_ascii=False
        ),
        full_json=json.dumps(data, ensure_ascii=False),
    )
