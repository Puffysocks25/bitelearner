from html import unescape
from io import BytesIO
from pathlib import Path
import re
import tempfile
import json
from urllib.parse import urlparse, parse_qs, quote
from urllib.request import Request, urlopen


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


def _parse_subtitle_content(raw, suffix):
    if suffix == ".json3":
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


def _read_subtitle_file(path):
    raw = Path(path).read_text(encoding="utf-8", errors="replace")
    return _parse_subtitle_content(raw, Path(path).suffix.lower())


_INVIDIOUS_INSTANCES = None


def _invidious_instances():
    """Get a small set of currently healthy HTTPS instances from Invidious' official registry."""
    global _INVIDIOUS_INSTANCES
    if _INVIDIOUS_INSTANCES is not None:
        return _INVIDIOUS_INSTANCES
    try:
        request = Request(
            "https://api.invidious.io/instances.json?sort_by=health",
            headers={"User-Agent": "BiteLearner/1.0 (caption retrieval)"},
        )
        with urlopen(request, timeout=4) as response:
            entries = json.loads(response.read(1_000_000).decode("utf-8"))
        instances = []
        for entry in entries if isinstance(entries, list) else []:
            if not isinstance(entry, list) or len(entry) < 2 or not isinstance(entry[1], dict):
                continue
            details = entry[1]
            uri = details.get("uri", "")
            parsed = urlparse(uri)
            monitor = details.get("monitor") or {}
            if (
                parsed.scheme == "https"
                and parsed.hostname
                and details.get("type") == "https"
                and monitor.get("last_status") == 200
                and float(monitor.get("uptime", 0) or 0) >= 90
            ):
                instances.append(uri.rstrip("/"))
            if len(instances) >= 3:
                break
        _INVIDIOUS_INSTANCES = instances
    except Exception:
        _INVIDIOUS_INSTANCES = []
    return _INVIDIOUS_INSTANCES


def _invidious_get(path, preferred_host=None):
    """Fetch a path from a healthy public Invidious instance, with strict host checks."""
    for base in _invidious_instances():
        if preferred_host and urlparse(base).hostname != preferred_host:
            continue
        host = urlparse(base).hostname
        try:
            request = Request(
                base + path,
                headers={"User-Agent": "BiteLearner/1.0 (caption retrieval)"},
            )
            with urlopen(request, timeout=5) as response:
                final = urlparse(response.geturl())
                if final.scheme != "https" or final.hostname != host:
                    continue
                return response.read(2_000_000), host
        except Exception:
            continue
    raise ValueError("No public Invidious caption source responded.")


def _invidious_transcript(video_id):
    """Last lightweight caption fallback; does not download or transcribe video audio."""
    raw, host = _invidious_get(f"/api/v1/captions/{quote(video_id)}")
    payload = json.loads(raw.decode("utf-8", errors="replace"))
    captions = payload.get("captions", []) if isinstance(payload, dict) else []
    english = [
        item for item in captions
        if isinstance(item, dict)
        and (
            str(item.get("languageCode", "")).lower().startswith("en")
            or str(item.get("label", "")).lower().startswith("english")
        )
        and item.get("label")
    ]
    if not english:
        raise ValueError("No English captions were listed by the alternative source.")
    # Invidious returns WebVTT when a caption label is selected.
    label = english[0]["label"]
    raw, caption_host = _invidious_get(
        f"/api/v1/captions/{quote(video_id)}?label={quote(label)}", preferred_host=host
    )
    if caption_host != host:
        # The same caption label should be requested from the instance that listed it.
        raise ValueError("Alternative caption source changed during retrieval.")
    text = _parse_subtitle_content(raw.decode("utf-8", errors="replace"), ".vtt")
    if not text.strip():
        raise ValueError("No English captions were returned by the alternative source.")
    return text, f"English captions via Invidious ({host})"


def _invidious_playlist(playlist_id):
    videos = []
    seen = set()
    host = None
    # The API paginates large playlists. Cap the fallback to avoid runaway imports.
    for page in range(1, 21):
        path = f"/api/v1/playlists/{quote(playlist_id)}?page={page}"
        raw, page_host = _invidious_get(path, preferred_host=host)
        host = host or page_host
        info = json.loads(raw.decode("utf-8", errors="replace"))
        entries = info.get("videos", []) if isinstance(info, dict) else []
        if not entries:
            break
        for entry in entries:
            video_id = entry.get("videoId") if isinstance(entry, dict) else None
            if not video_id or video_id in seen:
                continue
            seen.add(video_id)
            videos.append({
                "id": video_id,
                "title": entry.get("title") or f"YouTube video {video_id}",
                "url": f"https://www.youtube.com/watch?v={video_id}",
            })
    if not videos:
        raise ValueError("The alternative source did not return any playlist videos.")
    return videos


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
            "socket_timeout": 10,
            "retries": 1,
            "extractor_retries": 1,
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
        errors.append(f"{type(exc).__name__}: {exc}")

    try:
        text, source_ref = _youtube_dlp_transcript(f"https://www.youtube.com/watch?v={video_id}")
        return text, source_ref
    except Exception as exc:
        errors.append(f"{type(exc).__name__}: {exc}")

    try:
        text, source_ref = _invidious_transcript(video_id)
        return text, source_ref
    except Exception as exc:
        errors.append(f"{type(exc).__name__}: {exc}")

    error_text = " ".join(errors).lower()
    if any(token in error_text for token in ("ipblocked", "requestblocked", "http error 429", "too many requests")):
        raise ValueError(
            "YouTube is limiting caption access from the app's hosting server. "
            "Bite Learner also tried an alternative public caption source, but it wasn't available. "
            "Other videos in the playlist can still import normally."
        ) from None
    raise ValueError(
        "Bite Learner couldn't retrieve captions for this video. It may not have captions, "
        "or the available free sources may be temporarily unavailable. Other playlist "
        "videos can still import normally."
    ) from None


def youtube_playlist_videos(url):
    """Return playlist videos in order, using yt-dlp then an alternative public API."""
    if not is_youtube_playlist(url):
        raise ValueError("Paste a YouTube playlist link to import a playlist.")

    playlist_id = (parse_qs(urlparse(url.strip()).query).get("list") or [None])[0]
    try:
        import yt_dlp
        options = {
            "extract_flat": "in_playlist",
            "skip_download": True,
            "quiet": True,
            "no_warnings": True,
            "ignoreerrors": True,
            "noplaylist": False,
            "socket_timeout": 8,
            "retries": 1,
            "extractor_retries": 1,
        }
        with yt_dlp.YoutubeDL(options) as ydl:
            info = ydl.extract_info(url, download=False)
        videos = []
        seen = set()
        for entry in (info or {}).get("entries") or []:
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
        if videos:
            return videos
    except Exception:
        pass

    if playlist_id:
        try:
            return _invidious_playlist(playlist_id)
        except Exception:
            pass

    raise ValueError(
        "Bite Learner couldn't read this playlist through its free import sources. "
        "Check that the playlist is public or unlisted, then try again later."
    ) from None
