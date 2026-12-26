from __future__ import annotations

import os
import shutil

import pytest

from reel_scout.transcribe import find_subtitle, is_translated_track
from reel_scout.transcribe.vtt import _lang_from_path, _parse_ts, parse_vtt


@pytest.fixture
def workdir():
    # The global pytest tmp_path is unwritable on this PC (sandbox ACL), so use a
    # self-managed dir next to the test file instead.
    d = os.path.join(os.path.dirname(__file__), "_vtt_tmp")
    if os.path.exists(d):
        shutil.rmtree(d, ignore_errors=True)
    os.makedirs(d, exist_ok=True)
    try:
        yield d
    finally:
        shutil.rmtree(d, ignore_errors=True)

SAMPLE = """WEBVTT
Kind: captions
Language: en

00:00:00.000 --> 00:00:02.000 align:start position:0%
hello everyone

00:00:02.000 --> 00:00:04.000 align:start position:0%
hello everyone<00:00:02.500><c> and</c><00:00:03.000><c> welcome</c>

00:00:04.000 --> 00:00:06.000
and welcome

00:00:06.000 --> 00:00:08.000
to the show today

00:00:08.000 --> 00:00:10.000
to the show today
"""


# Real YouTube auto-sub layout (structure copied from a downloaded en-orig track,
# words replaced): a karaoke cue whose first line is a lone space, a 10 ms cue
# holding the finished line, then "<previous line>\n<new line with tags>".
ROLLING_SAMPLE = """WEBVTT
Kind: captions
Language: en

00:00:00.000 --> 00:00:01.750 align:start position:0%

the<00:00:00.240><c> quick</c><00:00:00.320><c> brown</c><00:00:00.600><c> fox</c>

00:00:01.750 --> 00:00:01.760 align:start position:0%
the quick brown fox


00:00:01.760 --> 00:00:03.430 align:start position:0%
the quick brown fox
jumps<00:00:02.280><c> over</c><00:00:02.800><c> the</c><00:00:02.920><c> lazy</c><00:00:03.240><c> dog</c>

00:00:03.430 --> 00:00:03.440 align:start position:0%
jumps over the lazy dog


00:00:03.440 --> 00:00:05.030 align:start position:0%
jumps over the lazy dog
while<00:00:03.600><c> the</c><00:00:03.720><c> cat</c><00:00:03.840><c> sleeps</c>

00:00:05.030 --> 00:00:05.040 align:start position:0%
while the cat sleeps


00:00:05.040 --> 00:00:06.150 align:start position:0%
while the cat sleeps
by<00:00:05.200><c> the</c><00:00:05.520><c> warm</c><00:00:05.760><c> window</c>

00:00:06.150 --> 00:00:06.160 align:start position:0%
by the warm window

"""


class TestParseTs:
    def test_hms(self) -> None:
        assert abs(_parse_ts("00:00:02.500") - 2.5) < 1e-6
        assert abs(_parse_ts("01:02:03.000") - 3723.0) < 1e-6

    def test_ms(self) -> None:
        assert abs(_parse_ts("01:02.250") - 62.25) < 1e-6

    def test_comma_decimal(self) -> None:
        assert abs(_parse_ts("00:00:01,500") - 1.5) < 1e-6


class TestLangFromPath:
    def test_lang_extraction(self) -> None:
        assert _lang_from_path("/x/yt_abc.en.vtt") == "en"
        assert _lang_from_path("/x/yt_abc.zh-Hant.vtt") == "zh-Hant"
        assert _lang_from_path("/x/yt_abc.vtt") == ""

    def test_ytdlp_orig_marker_does_not_reach_the_language_column(self) -> None:
        """``en-orig`` is yt-dlp bookkeeping, not a language.

        Three transcripts in the library carry ``language = 'en-orig'`` while 52
        carry ``'en'`` for the same language -- the only difference is which path
        wrote the row. Nothing broke loudly; a ``GROUP BY language`` just quietly
        reported one more language than the corpus has.

        Regions and scripts stay: ``zh-TW`` and ``pt-BR`` are real, more specific
        answers, and dropping them would lose information to fix a different bug.
        """
        assert _lang_from_path("/x/yt_abc.en-orig.vtt") == "en"
        assert _lang_from_path("/x/yt_abc.zh-orig.vtt") == "zh"
        assert _lang_from_path("/x/yt_abc.en-ORIG.vtt") == "en"
        assert _lang_from_path("/x/yt_abc.zh-TW.vtt") == "zh-TW"
        assert _lang_from_path("/x/yt_abc.pt-BR.vtt") == "pt-BR"


def _write(path: str, content: str) -> None:
    with open(path, "w", encoding="utf-8") as f:
        f.write(content)


class TestParseVtt:
    def test_parse_and_dedupe(self, workdir) -> None:
        p = os.path.join(workdir, "sample.en.vtt")
        _write(p, SAMPLE)
        r = parse_vtt(p)
        assert r.language == "en"
        assert r.model == "native-subtitles"
        assert r.duration_sec == 8.0
        # rolling duplicates collapsed
        assert r.text_full.count("hello everyone") == 1
        assert r.text_full.count("to the show today") == 1
        assert "welcome" in r.text_full
        # inline <...> tags stripped
        assert "<" not in r.text_full

    def test_two_line_rolling_cues_emit_each_line_once(self, workdir) -> None:
        """The shape YouTube auto-subs actually ship, which SAMPLE does not cover.

        Every cue is "<line already shown>\\n<new line>", with a 10 ms single-line
        cue in between. The next cue opens with the *second* line of the previous
        one, so whole-cue comparison never matched and each line was emitted twice.
        """
        p = os.path.join(workdir, "rolling.en-orig.vtt")
        _write(p, ROLLING_SAMPLE)
        r = parse_vtt(p)
        assert r.text_full == (
            "the quick brown fox jumps over the lazy dog "
            "while the cat sleeps by the warm window"
        )

    def test_html_entities_are_unescaped(self, workdir) -> None:
        """Captions arrive HTML-escaped; the parser was not undoing it.

        ``&gt;&gt;`` is how YouTube marks a speaker change, so it lands at the very
        start of the transcript -- the first thing a reader or an LLM sees. Three of
        the six natively-subtitled transcripts in the library open with it.
        """
        p = os.path.join(workdir, "entities.en.vtt")
        _write(p, ENTITY_SAMPLE)
        r = parse_vtt(p)
        assert r.text_full == ">> Both of my parents & I don't agree"

    def test_escaped_markup_survives_the_tag_stripper(self, workdir) -> None:
        """Order-of-operations guard, not a hypothetical.

        Unescape before the tag stripper and a caption that escaped its angle
        brackets on purpose becomes markup, gets deleted, and the text vanishes with
        no error anywhere.
        """
        p = os.path.join(workdir, "escaped.en.vtt")
        _write(p, ESCAPED_MARKUP_SAMPLE)
        r = parse_vtt(p)
        assert r.text_full == "use <div> for that"

    def test_empty_file(self, workdir) -> None:
        p = os.path.join(workdir, "empty.en.vtt")
        _write(p, "WEBVTT\n\n")
        r = parse_vtt(p)
        assert r.segments == []
        assert r.text_full == ""


ENTITY_SAMPLE = """WEBVTT

00:00:00.000 --> 00:00:02.000
&gt;&gt; Both of my parents &amp; I don&#39;t agree
"""

ESCAPED_MARKUP_SAMPLE = """WEBVTT

00:00:00.000 --> 00:00:02.000
use &lt;div&gt; for that
"""


class TestFindSubtitle:
    def test_prefers_chinese_original_over_a_plain_english_track(self, workdir) -> None:
        # 壽司／紅眼／Snaplab (2026-10-02): the creator's own English
        # translation sits under a plain `en`/`en-US` code next to the `zh`
        # original. Nothing in the name says "translation", so English used to
        # win the tie-break and the transcript came back in English.
        video = os.path.join(workdir, "yt_abc.mp4")
        _write(video, "")
        _write(os.path.join(workdir, "yt_abc.zh.vtt"), "WEBVTT\n")
        _write(os.path.join(workdir, "yt_abc.en-US.vtt"), "WEBVTT\n")
        found = find_subtitle(video)
        assert found is not None
        assert found.endswith(".zh.vtt")

    def test_english_alone_is_still_used(self, workdir) -> None:
        video = os.path.join(workdir, "yt_abc.mp4")
        _write(video, "")
        _write(os.path.join(workdir, "yt_abc.fr.vtt"), "WEBVTT\n")
        _write(os.path.join(workdir, "yt_abc.en.vtt"), "WEBVTT\n")
        assert find_subtitle(video).endswith(".en.vtt")

    @pytest.mark.parametrize("present,expected", [
        (("zh-Hans", "zh", "zh-HK", "zh-TW", "zh-Hant"), "zh-Hant"),
        (("zh-Hans", "zh", "zh-HK", "zh-TW"), "zh-TW"),
        (("zh-Hans", "zh", "zh-HK"), "zh-HK"),
        (("zh-Hans", "zh", "en"), "zh"),
        (("zh-CN", "en"), "zh-CN"),  # Simplified original still beats English
    ])
    def test_chinese_preference_order(self, workdir, present, expected) -> None:
        video = os.path.join(workdir, "yt_abc.mp4")
        _write(video, "")
        for lang in present:
            _write(os.path.join(workdir, "yt_abc.%s.vtt" % lang), "WEBVTT\n")
        assert find_subtitle(video).endswith(".%s.vtt" % expected)

    def test_none_when_absent(self, workdir) -> None:
        video = os.path.join(workdir, "yt_abc.mp4")
        _write(video, "")
        assert find_subtitle(video) is None

    def test_none_for_empty_path(self) -> None:
        assert find_subtitle("") is None

    def test_falls_back_to_any_vtt(self, workdir) -> None:
        video = os.path.join(workdir, "yt_abc.mp4")
        _write(video, "")
        _write(os.path.join(workdir, "yt_abc.fr.vtt"), "WEBVTT\n")
        found = find_subtitle(video)
        assert found is not None
        assert found.endswith(".fr.vtt")


class TestTranslatedTrackDetection:
    """YouTube names auto-translated tracks ``<target>-<source>``.

    `yt-dlp --list-subs` on a Taiwanese video lists the original as a bare
    ``zh-TW`` with no display name, then ~100 translations of it — ``en-zh-TW``
    shows as "English from Chinese (Taiwan)". The distinguishing feature is that a
    translated code carries a *second language* subtag, which a plain locale never
    does.
    """

    @pytest.mark.parametrize(
        "lang",
        ["zh-TW", "zh-Hant", "zh", "en", "en-US", "pt-BR", "en-orig", "es-419"],
    )
    def test_originals_are_not_translations(self, lang: str) -> None:
        assert not is_translated_track(lang), f"{lang} is an original track"

    @pytest.mark.parametrize(
        "lang",
        ["en-zh-TW", "zh-Hant-zh-TW", "zh-Hans-zh-TW", "bho-zh-TW", "ja-en"],
    )
    def test_translations_are_detected(self, lang: str) -> None:
        assert is_translated_track(lang), f"{lang} is a machine translation"


class TestFindSubtitleSkipsTranslations:
    """Regression: a Mandarin video came back transcribed into English.

    The download step asks for ``--sub-langs en.*,zh.*``, which matches the
    translated ``en-zh-TW`` track, and the old preference order tried ``en``
    first — so the English machine translation beat the ``zh-TW`` original and
    nothing in the output said so. The stored transcript for one 壹加壹 video
    opened "I'm so nervous!" for a sentence nobody spoke in English.
    """

    def test_original_beats_translation_even_when_translation_is_preferred_lang(
        self, workdir
    ) -> None:
        video = os.path.join(workdir, "yt_abc.mp4")
        _write(video, "")
        # Exactly the pair that shipped the bug: preferred language, but only as a
        # translation, against the video's real language.
        _write(os.path.join(workdir, "yt_abc.en-zh-TW.vtt"), "WEBVTT\n")
        _write(os.path.join(workdir, "yt_abc.zh-TW.vtt"), "WEBVTT\n")
        found = find_subtitle(video)
        assert found is not None
        assert found.endswith(".zh-TW.vtt"), (
            "picked the machine translation over the original track"
        )

    def test_returns_none_when_only_translations_exist(self, workdir) -> None:
        """Whisper on the real audio beats somebody else's translation."""
        video = os.path.join(workdir, "yt_abc.mp4")
        _write(video, "")
        _write(os.path.join(workdir, "yt_abc.en-zh-TW.vtt"), "WEBVTT\n")
        _write(os.path.join(workdir, "yt_abc.ja-zh-TW.vtt"), "WEBVTT\n")
        assert find_subtitle(video) is None

    def test_says_so_when_it_declines(self, workdir, capsys) -> None:
        """Silently falling back is how this went unnoticed for 110 videos."""
        video = os.path.join(workdir, "yt_abc.mp4")
        _write(video, "")
        _write(os.path.join(workdir, "yt_abc.en-zh-TW.vtt"), "WEBVTT\n")
        find_subtitle(video)
        out = capsys.readouterr().out
        assert "auto-translated" in out and "en-zh-TW" in out

    def test_en_orig_is_still_usable(self, workdir) -> None:
        """yt-dlp's own ``-orig`` marker is an original, not a translation."""
        video = os.path.join(workdir, "yt_abc.mp4")
        _write(video, "")
        _write(os.path.join(workdir, "yt_abc.en-orig.vtt"), "WEBVTT\n")
        found = find_subtitle(video)
        assert found is not None
        assert found.endswith(".en-orig.vtt")


def test_escaped_caption_styling_is_dropped_but_other_escaped_text_stays():
    from reel_scout.transcribe.vtt import _clean_text
    assert _clean_text("&lt;b&gt;bold line&lt;/b&gt;") == "bold line"
    assert _clean_text("use &lt;body&gt; and a &lt; b") == "use <body> and a < b"
