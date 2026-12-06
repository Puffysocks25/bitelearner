from bitelearner.ingest import (
    _parse_subtitle_content,
    _video_id,
    is_youtube_playlist,
)


def test_detects_watch_video_with_playlist_parameter():
    url = "https://www.youtube.com/watch?v=abc123&list=PL123"
    assert is_youtube_playlist(url)
    assert _video_id(url) == "abc123"


def test_detects_playlist_url():
    assert is_youtube_playlist("https://www.youtube.com/playlist?list=PL123")


def test_video_id_supports_shorts_and_short_links():
    assert _video_id("https://youtu.be/abc123") == "abc123"
    assert _video_id("https://www.youtube.com/shorts/abc123") == "abc123"


def test_parses_webvtt_captions():
    raw = """WEBVTT

00:00:01.000 --> 00:00:03.000
Hello &amp; welcome

00:00:04.000 --> 00:00:05.000
Second line
"""
    parsed = _parse_subtitle_content(raw, ".vtt")
    assert "[00:01] Hello & welcome" in parsed
    assert "[00:04] Second line" in parsed


def test_parses_json3_captions():
    raw = '{"events":[{"tStartMs":2500,"segs":[{"utf8":"Hello "},{"utf8":"there"}]}]}'
    assert _parse_subtitle_content(raw, ".json3") == "[00:02] Hello there"
