from __future__ import annotations

import json
import os
import re
import subprocess
from typing import Any, Dict, List, Optional, Tuple

from .base import BaseCrawler, VideoMeta
from .rate_limiter import get_limiter
from . import ytdlp
from .. import config
from .. import ffprobe
from ..utils.stderr import warn
from ..transcribe import zh_track_rank


def _landed(result, expected: str) -> bool:
    """Did this yt-dlp run actually produce the file we asked for?

    Instagram and TikTok check ``returncode`` and raise on non-zero
    (``instagram.py``, ``tiktok.py``); YouTube was the odd one out, treating
    file existence as the sole success signal and never reading the status at
    all. That made every "a file is sitting there" case -- stale leftovers, a
    partial from a killed run -- indistinguishable from a completed download.

    Both conditions, because either alone lies: a non-zero exit with a file
    present is a partial, and a zero exit with no file is yt-dlp declining to do
    anything at all.
    """
    return result.returncode == 0 and os.path.exists(expected)


_MIN_DOWNLOAD_TIMEOUT = 300
# Seconds of download budget per second of video. 0.1 gives the 3h41m clip
# 1331s against a measured 254-267s -- headroom for a slower link without
# letting a stuck transfer hang a batch for hours on short clips.
_DOWNLOAD_TIMEOUT_PER_SEC = 0.1


def _cookie_args() -> List[str]:
    """`--cookies <private copy>` for yt-dlp when YT_COOKIES_FILE is set.

    Resolved per invocation: every yt-dlp call gets its own throwaway copy,
    because yt-dlp rewrites --cookies on exit and concurrent runs racing on
    that rewrite destroy the jar (see ytdlp.private_cookie_copy). A configured
    path that does not exist is reported, not raised: public videos often work
    logged-out, but a silent skip would send the user to re-export cookies
    that were never being sent.
    """
    path = config.yt_cookies_file()
    if not path:
        return []
    if not os.path.exists(path):
        warn("[youtube] YT_COOKIES_FILE does not exist, fetching without "
             "cookies: %s" % path)
        return []
    return ["--cookies", ytdlp.private_cookie_copy(path)]


def _download_timeout(duration) -> int:
    try:
        scaled = int(float(duration) * _DOWNLOAD_TIMEOUT_PER_SEC)
    except (TypeError, ValueError):
        scaled = 0
    return max(_MIN_DOWNLOAD_TIMEOUT, scaled)


def _primary(code: str) -> str:
    return code.split("-")[0].lower()


_HANT = {"hant", "tw", "hk", "mo"}
_HANS = {"hans", "cn", "sg", "my"}


def _script_family(code: str) -> Optional[str]:
    tags = {t.lower() for t in code.split("-")[1:]}
    if tags & _HANT:
        return "hant"
    if tags & _HANS:
        return "hans"
    return None


def _best_match(candidates: List[str], lang: str) -> Optional[str]:
    """Same-language candidates -> one code, deterministically.

    Exact code first (``-orig`` stripped), then the only candidate, then the one
    in the same Chinese script family (zh-Hant <-> zh-TW, never zh-Hans), then
    the alphabetically first -- never "whichever yt-dlp happened to list first".
    """
    if not candidates:
        return None
    # Chinese that is not spoken-as-Simplified: the fixed preference order
    # (zh-Hant > zh-TW > zh-HK > zh > ...) decides, not the exact code. YouTube
    # reports `language` as bare ``zh`` for plenty of Taiwanese uploads, and the
    # alphabetical fallback below then handed ``zh-Hans`` the win over
    # ``zh-Hant`` ("Hans" < "Hant"). A Simplified-spoken clip keeps the
    # exact/family match, so its own Simplified track stays the one we read.
    if _primary(lang) == "zh" and _script_family(lang) != "hans":
        return min(candidates, key=lambda c: (zh_track_rank(c), c))

    def bare(code: str) -> str:
        return code[:-5] if code.endswith("-orig") else code

    exact = [c for c in candidates if bare(c).lower() == lang.lower()]
    if exact:
        return sorted(exact)[0]
    if len(candidates) == 1:
        return candidates[0]
    fam = _script_family(lang)
    if fam:
        same = [c for c in candidates if _script_family(bare(c)) == fam]
        if same:
            return sorted(same)[0]
    return sorted(candidates)[0]


def choose_caption_track(info: Dict[str, Any]) -> Tuple[str, Optional[str], bool]:
    """Pick the one caption track that is in the language actually spoken.

    Returns ``("pick", code, is_auto)``, ``("none", None, False)`` when the
    metadata shows no track in the spoken language (so Whisper should run), or
    ``("legacy", None, False)`` when the metadata cannot decide.

    The old fetch asked for ``en.*,zh.*`` and let find_subtitle sort it out on
    disk. is_translated_track catches YouTube's ``<target>-<source>`` codes, but
    the automatic-captions list also carries translations under *bare* codes:
    a Japanese OVA (0DA5QflpGHA) offers ``ja-orig`` (the ASR) next to ``en``,
    ``zh-Hans`` and ``zh-Hant`` -- all machine translations of the Japanese,
    indistinguishable by name from a real ``en`` track. With ``en`` first in
    the preference order, the transcript would have been an English
    translation. A Taiwanese video (3aHhxOTwrZQ) has uploaded ``zh-TW`` and
    ``en-US`` plus auto ``en``: same outcome.

    What does distinguish them is in the metadata, not the filename:
    ``language`` says what is spoken, ``subtitles`` holds uploaded tracks and
    ``automatic_captions`` marks its ASR original with ``-orig``.
    """
    lang = info.get("language") or ""
    uploaded = [k for k in (info.get("subtitles") or {}) if k != "live_chat"]
    auto = list((info.get("automatic_captions") or {}).keys())
    origs = [k for k in auto if k.endswith("-orig")]

    if lang:
        hit = _best_match([k for k in uploaded if _primary(k) == _primary(lang)], lang)
        if hit:
            return "pick", hit, False
        hit = _best_match([k for k in origs if _primary(k) == _primary(lang)], lang)
        if hit:
            return "pick", hit, True
        if not origs:
            # No ASR marker at all. A bare track in the spoken language is the
            # only thing that can be the original; when several qualify
            # (zh-TW / zh-Hans / zh-Hant) the others are translations of it and
            # there is nothing in the metadata to say which -- so only a unique
            # or exact match counts.
            same = [k for k in auto if _primary(k) == _primary(lang)]
            exact = [k for k in same if k.lower() == lang.lower()]
            if exact or len(same) == 1:
                return "pick", (exact or same)[0], True
        if uploaded or auto:
            return "none", None, False
        return "legacy", None, False

    if len(uploaded) == 1:
        return "pick", uploaded[0], False
    zh_uploaded = [k for k in uploaded if _primary(k) == "zh"]
    if zh_uploaded:
        # No spoken-language field and several uploaded tracks: the old answer
        # was "legacy", which fetched en.*,zh.* and let English win on disk --
        # and a creator's own English *translation* (plain ``en-US``, nothing
        # in the name says translation) is exactly what came back. Read the
        # Chinese one. Uploaded still beats auto: this branch never looks at
        # automatic_captions.
        return "pick", min(zh_uploaded, key=lambda c: (zh_track_rank(c), c)), False
    if not uploaded and len(origs) == 1:
        return "pick", origs[0], True
    if not uploaded and len(auto) == 1:
        return "pick", auto[0], True
    return "legacy", None, False


class YouTubeCrawler(BaseCrawler):
    platform = "youtube"

    def extract_id(self, url: str) -> str:
        # Handle youtu.be/ID, youtube.com/watch?v=ID, youtube.com/shorts/ID
        patterns = [
            re.compile(r"youtu\.be/([a-zA-Z0-9_-]{11})"),
            re.compile(r"youtube\.com/watch\?.*v=([a-zA-Z0-9_-]{11})"),
            re.compile(r"youtube\.com/shorts/([a-zA-Z0-9_-]{11})"),
        ]
        for p in patterns:
            m = p.search(url)
            if m:
                return m.group(1)
        raise ValueError(f"Cannot extract YouTube video ID from: {url}")

    def _fetch_subtitles(self, url: str, output_template: str,
                         info: Optional[Dict[str, Any]] = None) -> None:
        """Fetch native + auto-generated subs alongside the media. Best effort.

        When subs exist the transcribe step can skip local Whisper entirely (招①);
        they are converted to vtt so the stdlib parser can read them. Cloud ASR is
        intentionally NOT used.

        Every failure here is swallowed — no captions, or HTTP 429 from the caption
        endpoint, just means we fall back to local Whisper. 429 is routine and gets
        likelier the more videos you pull, which is exactly what channel crawling
        does, so it must never cost us media we already downloaded.
        """
        decision, code, auto = choose_caption_track(info or {})
        if decision == "none":
            print("  No caption track in the spoken language (%s); "
                  "using Whisper on the audio instead." % (info or {}).get("language"))
            return
        if decision == "pick":
            write = ["--write-auto-subs"] if auto else ["--write-subs"]
            langs = re.escape(code)
        else:
            write = ["--write-subs", "--write-auto-subs"]
            langs = "en.*,zh.*"
        cmd = ytdlp.cmd(
            "--skip-download",
            *write,
            "--sub-langs", langs,
            "--convert-subs", "vtt",
            "-o", output_template,
            "--no-playlist",
            "--remote-components", "ejs:github",
            *_cookie_args(),
            "--", url,  # "--": a URL is never an option
        )
        try:
            subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=120)
        except Exception:
            pass

    def download(self, url: str, output_dir: Optional[str] = None) -> VideoMeta:
        if output_dir is None:
            output_dir = config.VIDEOS_DIR

        limiter = get_limiter(self.platform)
        limiter.wait()

        vid = self.extract_id(url)
        output_template = os.path.join(output_dir, f"yt_{vid}.%(ext)s")

        # First get metadata
        meta_cmd = ytdlp.cmd(
            "--dump-json",
            "--no-download",
            "--remote-components", "ejs:github",
            *_cookie_args(),
            "--", url,  # "--": a URL is never an option
        )
        result = subprocess.run(
            meta_cmd, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=60,
        )
        if result.returncode != 0:
            raise RuntimeError(f"yt-dlp metadata failed: {ytdlp.format_error(result.stderr)}")

        info = json.loads(result.stdout)

        # Media only. Subtitles are fetched by a separate invocation below —
        # asking for both at once means a caption-endpoint failure takes the media
        # down with it. --no-abort-on-error does not prevent that: it governs
        # whether yt-dlp continues to the *next* playlist entry, not whether one
        # entry survives a partial failure.
        # Prefer what Apple's media stack can actually decode. The chain (and
        # the measurement behind it) lives in ytdlp.apple_safe_format() so the
        # Instagram and TikTok crawlers cannot drift away from it -- they did,
        # for months, and that is where 88 of the 103 unplayable files came
        # from.
        #
        # Two corrections to what this comment used to claim, both from a real
        # iPad on 2026-08-25 rather than from platform lore:
        #   - it said VP9 is decoded "only inside WebM". What was measured is
        #     narrower and sufficient: vp9-in-mp4 does not play. Same clip,
        #     same server, re-encoded to h264 -> plays. One variable.
        #   - it said Opus in MP4 "fails on Apple platforms for the same
        #     reason". That is wrong. h264 + opus plays, with sound. The audio
        #     codec was never part of this.
        # AV1 does not play either, consistent with it needing a hardware
        # decoder that this device lacks.
        expected = os.path.join(output_dir, f"yt_{vid}.mp4")
        # A leftover file at the destination makes yt-dlp exit 0 without
        # transferring anything, and the checks below read that as success.
        ytdlp.clear_unusable_output(expected)

        # A flat 300s was sized for short-form. A 3h41m livestream archive
        # (M7Is_ogGLDg, 2026-10-01) took 254s and 267s at 720p on two runs --
        # 85-89% of the budget, so a slower link or a longer clip tips it over.
        # Scale with what the metadata says we are about to fetch.
        timeout = _download_timeout(info.get("duration"))

        def _download(selector: str, *extra: str):
            cmd = ytdlp.cmd(
                "-f", selector,
                "--merge-output-format", "mp4",
                "-o", output_template,
                "--no-playlist",
                "--remote-components", "ejs:github",
                *_cookie_args(),
                *extra,
                "--", url,  # "--": a URL is never an option
            )
            try:
                return subprocess.run(
                    cmd, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=timeout,
                )
            except subprocess.TimeoutExpired:
                # A timeout is a failed attempt like any other: it should reach
                # the progressive fallback and be named in the final error, not
                # escape as an exception that skips both.
                return subprocess.CompletedProcess(
                    cmd, 1, "", f"ERROR: yt-dlp timed out after {timeout}s",
                )

        result = _download(ytdlp.apple_safe_format(720))
        first_result = result

        if not _landed(result, expected):
            # The `/` chain above only degrades while *choosing* a format. Once a
            # format is chosen and the download itself dies — 403 on the separate
            # video stream is the one seen in the wild (E8Bx9OlpmdM, 2026-08-13)
            # — yt-dlp does not walk to the next selector. It just fails, and the
            # clip never enters the library.
            #
            # So the fallback has to live here, at the download layer. Progressive
            # (pre-muxed) formats come from a different URL than the separate
            # streams, so they are frequently reachable when the split ones are
            # not: that same 403'd video downloaded fine at `-f 18`.
            #
            # Quality-first stays first. This is the "something beats nothing"
            # floor, not a new default — the previous chain's own comment makes
            # the same trade for AV1.
            #
            # `--no-continue` is load-bearing, not tidiness. yt-dlp resumes a
            # partial by default, and both attempts write to the same
            # `yt_<id>.mp4.part`: if the first selector landed on a progressive
            # format and died mid-transfer, the second would issue a Range
            # request for a *different* format's stream and append it to those
            # bytes. Nothing validates that the two halves are the same video.
            # The result is a corrupt file that exists, so the check below reads
            # it as success — the exact failure this whole change is about.
            #
            # Say so out loud. The fallback usually lands on 360p, and silently
            # handing back a lower-quality clip is its own quiet wrongness.
            warn(
                "  yt-dlp: preferred formats produced no file; retrying with a"
                " progressive format (expect lower quality)"
            )
            result = _download(
                "18/best[ext=mp4][protocol^=http]/best[ext=mp4]/best",
                "--no-continue",
            )

        if not _landed(result, expected):
            # No media produced -> genuine download failure (not a subtitle hiccup).
            #
            # Report both attempts. Reporting only the last one hid the real
            # failure on M7Is_ogGLDg (2026-10-01): the retry died on "Requested
            # format is not available" -- a livestream archive has no format 18
            # -- and that was the whole message, so the reason the preferred
            # formats failed was unrecoverable.
            if result is first_result:
                detail = ytdlp.format_error(result.stderr)
            else:
                detail = (
                    "preferred formats: %s\nprogressive retry: %s" % (
                        ytdlp.format_error(first_result.stderr) or "(no stderr)",
                        ytdlp.format_error(result.stderr) or "(no stderr)",
                    )
                )
            raise RuntimeError(f"yt-dlp download failed: {detail}")
        file_path = expected
        file_size = os.path.getsize(file_path) if file_path else 0

        if file_path:
            # The selector states a preference; yt-dlp is free to walk down to
            # an unconstrained rung. Until this line existed, nothing anywhere
            # measured the file that actually landed -- the clip downloaded,
            # analyzed and scored perfectly and failed only when a human opened
            # it on a phone. Warn, never fail: a bad codec is still worth its
            # transcript, keyframes and score.
            try:
                ffprobe.warn_if_not_apple_playable(file_path, os.path.basename(file_path))
            except Exception as exc:  # noqa: BLE001 - see below
                # The promise "a failed probe never costs a download that already
                # succeeded" has to be kept here, where the download is. ffprobe
                # catches the failures it knows about; this catches the ones it
                # does not. A missing binary must not turn a working clip into an
                # exception three frames up the stack.
                warn("  codec check skipped: %r" % (exc,))

        self._fetch_subtitles(url, output_template, info)

        meta = VideoMeta(
            platform=self.platform,
            platform_id=vid,
            url=url,
            title=info.get("title", ""),
            uploader=info.get("uploader", info.get("channel", "")),
            duration_sec=float(info.get("duration", 0)),
            upload_date=info.get("upload_date", ""),
            file_path=file_path,
            file_size_bytes=file_size,
        )
        # Record any subtitle yt-dlp wrote next to the media (en.* / zh.* .vtt).
        if file_path:
            from ..transcribe import find_subtitle
            sub = find_subtitle(file_path)
            if sub:
                meta.extra["subtitle_path"] = sub
        return meta

    def browse(self, url: str, limit: int = 30) -> List[VideoMeta]:
        """List videos from a YouTube channel/playlist page."""
        cmd = ytdlp.cmd(
            "--flat-playlist",
            "--dump-json",
            "--no-download",
            "--playlist-end", str(limit),
            "--remote-components", "ejs:github",
            *_cookie_args(),
            "--", url,  # "--": a URL is never an option
        )

        result = subprocess.run(
            cmd, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=120,
        )
        if result.returncode != 0:
            raise RuntimeError(f"yt-dlp browse failed: {ytdlp.format_error(result.stderr)}")

        entries = []
        for line in result.stdout.strip().splitlines():
            if not line.strip():
                continue
            try:
                info = json.loads(line)
            except json.JSONDecodeError:
                continue

            vid = info.get("id", "")
            entry_url = info.get("url") or info.get("webpage_url", "")
            if not entry_url and vid:
                entry_url = f"https://www.youtube.com/watch?v={vid}"

            entries.append(VideoMeta(
                platform=self.platform,
                platform_id=vid,
                url=entry_url,
                title=info.get("title", ""),
                uploader=info.get("uploader", info.get("channel", "")),
                duration_sec=float(info.get("duration") or 0),
                upload_date=info.get("upload_date", ""),
            ))

        return entries
