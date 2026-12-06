from html import unescape
from io import BytesIO
from pathlib import Path
import re
import tempfile
from urllib.parse import urlparse, parse_qs


def extract_upload(upload):
    name = upload.name.lower()
    data = upload.getvalue()
    if name.endswith(".pdf"):
        import fitz
        doc = fitz.open(stream=data, filetype="pdf")
        parts = []
        for i, page in enumerate(doc):
            parts.append(f"[Page {i + 1}]\n{page.get_text()}")
        return "\n\n".join(parts), f"PDF pages 1-{len(doc)}"
    if name.endswith(".docx"):
        from docx import Document
        doc = Document(BytesIO(data))
        return "\n".join(p.text for p in doc.paragraphs), "DOCX paragraphs"
    return data.decode("utf-8", errors="replace"), "Text file"


def is_youtube_playlist(url):
    parsed = urlparse(url.strip())
    host = parsed.netloc.lower().removeprefix("www.")
    return (
        host in {"youtube.com", "m.youtube.com", "music.youtube.com"}
        and ("list" in parse_qs(parsed.query) or parsed.path.rstrip("/") == "/playlist")
    )


def _video_id(url):
    parsed = urlparse(url.strip())
    host = parsed.netloc.lower().removeprefix("www.")
    query = parse_qs(parsed.query)
    if host == "youtu.be":
        return parsed.path.strip("/").split("/")[0] or None
    if host in {"youtube.com", "m.youtube.com", "music.youtube.com", "youtube-nocookie.com"}:
        if query.get("v"):
            return query["v"][0]
        parts = [part for part in parsed.path.split("/") if part]
        if len(parts) >= 2 and parts[0] in {"shorts", "embed", "live"}:
            return parts[1]
    return None


def _format_timestamp(seconds):
    seconds = int(seconds or 0)
    return f"[{seconds // 60:02d}:{seconds % 60:02d}]"


def _read_subtitle_file(path):
    raw = Path(path).read_text(encoding="utf-8", errors="replace")
    if path.endswith(".json3"):
        import json
        data = json.loads(raw)
        lines = []
        for event in data.get("events", []):
            text = "".join(segment.get("utf8", "") for segment in event.get("segs", []))
            text = text.strip()
            if text:
                lines.append(f"{_format_timestamp(event.get('tStartMs', 0) / 1000)} {text}")
        return "\n".join(lines)

    lines = []
    current_time = 0
    for line in raw.splitlines():
        line = line.strip().lstrip("\ufeff")
        if not line or line.upper().startswith(("WEBVTT", "NOTE", "STYLE", "REGION")):
            continue
        if "-->" in line:
            stamp = line.split("-->", 1)[0].strip()
            parts = stamp.replace(",", ".").split(":")
            try:
                current_time = sum(float(part) * factor for part, factor in zip(parts[::-1], (1, 60, 3600)))
            except ValueError:
                current_time = 0
            continue
        if line.isdigit():
            continue
        line = re.sub(r"<[^>]+>", "", line)
        line = unescape(line).strip()
        if line:
            lines.append(f"{_format_timestamp(current_time)} {line}")
    return "\n".join(lines)


def _youtube_dlp_transcript(url):
    """Try yt-dlp's subtitle downloader as a free fallback to transcript API."""
    import yt_dlp

    with tempfile.TemporaryDirectory(prefix="bitelearner-subs-") as temp_dir:
        options = {
            "quiet": True,
            "no_warnings": True,
            "skip_download": True,
            "writesubtitles": True,
            "writeautomaticsub": True,
            "subtitleslangs": ["en.*", "en"],
            "subtitlesformat": "json3/vtt/best",
            "outtmpl": str(Path(temp_dir) / "%(id)s.%(ext)s"),
            "overwrites": True,
        }
        with yt_dlp.YoutubeDL(options) as ydl:
            info = ydl.extract_info(url, download=True)
        files = sorted(
            path for path in Path(temp_dir).rglob("*")
            if path.is_file() and path.suffix.lower() in {".json3", ".vtt", ".srt"}
        )
        for path in files:
            text = _read_subtitle_file(str(path))
            if text.strip():
                return text, f"YouTube captions via yt-dlp ({(info or {}).get('id', 'video')})"
        requested = (info or {}).get("requested_subtitles") or {}
        for subtitle in requested.values():
            data = subtitle.get("data")
            if data:
                # Some yt-dlp extractors return subtitle contents without a file.
                text = re.sub(r"<[^>]+>", "", unescape(data)).strip()
                if text:
                    return text, f"YouTube captions via yt-dlp ({(info or {}).get('id', 'video')})"
    raise ValueError("No English captions could be retrieved for this video.")


def youtube_transcript(url):
    if is_youtube_playlist(url):
        raise ValueError("This is a playlist link. Import it using the playlist option.")
    video_id = _video_id(url)
    if not video_id:
        raise ValueError(
            "That doesn't look like a YouTube video link. Paste a video, Shorts or live-video URL."
        )

    errors = []
    try:
        from youtube_transcript_api import YouTubeTranscriptApi
        transcript = YouTubeTranscriptApi().fetch(video_id)
        snippets = transcript.to_raw_data()
        text = "\n".join(
            f"{_format_timestamp(s.get('start', 0))} {s.get('text', '')}"
            for s in snippets if s.get("text")
        )
        if text.strip():
            return text, f"YouTube video {video_id}; timestamps retained"
    except Exception as exc:
        errors.append(type(exc).__name__)

    try:
        text, source_ref = _youtube_dlp_transcript(f"https://www.youtube.com/watch?v={video_id}")
        return text, source_ref
    except Exception as exc:
        errors.append(type(exc).__name__)
        error_names = " ".join(errors).lower()
        if "ipblocked" in error_names or "requestblocked" in error_names:
            raise ValueError(
                "YouTube is limiting transcript access from the app's hosting server. "
                "Both free caption methods were tried, but neither could retrieve this video. "
                "Other videos in the playlist can still import normally."
            ) from None
        raise ValueError(
            "Bite Learner couldn't retrieve captions for this video. It may not have "
            "accessible captions, or YouTube may be limiting access. Other playlist "
            "videos can still import normally."
        ) from None


def youtube_playlist_videos(url):
    """Return video metadata for every entry in a YouTube playlist, in playlist order."""
    if not is_youtube_playlist(url):
        raise ValueError("Paste a YouTube playlist link to import a playlist.")
    try:
        import yt_dlp
    except ImportError:
        raise ValueError(
            "Playlist importing needs yt-dlp, which isn't installed in this deployment yet."
        ) from None

    options = {
        "extract_flat": "in_playlist",
        "skip_download": True,
        "quiet": True,
        "no_warnings": True,
        "ignoreerrors": True,
        "noplaylist": False,
    }
    try:
        with yt_dlp.YoutubeDL(options) as ydl:
            info = ydl.extract_info(url, download=False)
    except Exception:
        raise ValueError(
            "Bite Learner couldn't read this playlist. Check that it is public or unlisted "
            "and that the link is correct."
        ) from None

    if not info:
        raise ValueError(
            "Bite Learner couldn't read this playlist. Check that it is public or unlisted."
        )

    videos = []
    seen = set()
    for entry in info.get("entries") or []:
        if not entry:
            continue
        video_id = entry.get("id")
        if not video_id and entry.get("url"):
            candidate = str(entry["url"])
            video_id = candidate.rsplit("=", 1)[-1] if "://" not in candidate else _video_id(candidate)
        if not video_id or video_id in seen:
            continue
        seen.add(video_id)
        videos.append({
            "id": video_id,
            "title": entry.get("title") or f"YouTube video {video_id}",
            "url": f"https://www.youtube.com/watch?v={video_id}",
        })
    if not videos:
        raise ValueError("No accessible videos were found in that playlist.")
    return videos
