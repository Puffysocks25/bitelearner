from io import BytesIO
from urllib.parse import urlparse, parse_qs


def extract_upload(upload):
    name = upload.name.lower()
    data = upload.getvalue()
    if name.endswith(".pdf"):
        import fitz
        doc = fitz.open(stream=data, filetype="pdf")
        parts=[]
        for i,page in enumerate(doc):
            parts.append(f"[Page {i+1}]\n{page.get_text()}")
        return "\n\n".join(parts), f"PDF pages 1-{len(doc)}"
    if name.endswith(".docx"):
        from docx import Document
        doc=Document(BytesIO(data)); return "\n".join(p.text for p in doc.paragraphs), "DOCX paragraphs"
    return data.decode("utf-8", errors="replace"), "Text file"


def youtube_transcript(url):
    parsed = urlparse(url.strip())
    host = parsed.netloc.lower().removeprefix("www.")
    query = parse_qs(parsed.query)

    if host == "youtu.be":
        video_id = parsed.path.strip("/").split("/")[0]
    elif host in {"youtube.com", "m.youtube.com", "youtube-nocookie.com"}:
        video_id = query.get("v", [None])[0]
    else:
        video_id = None

    if not video_id:
        raise ValueError(
            "That doesn't look like a YouTube video link. Paste the URL of one video, "
            "not a channel or playlist."
        )

    from youtube_transcript_api import YouTubeTranscriptApi
    api = YouTubeTranscriptApi()
    try:
        transcript = api.fetch(video_id)
        snippets = transcript.to_raw_data()
    except Exception as e:
        detail = str(e).lower()
        error_type = type(e).__name__.lower()
        if any(term in detail or term in error_type for term in (
            "ipblocked", "requestblocked", "blocking requests", "blocked requests"
        )):
            raise ValueError(
                "YouTube is blocking transcript requests from Bite Learner's hosting "
                "server. This is a hosting restriction, so retrying here may not help. "
                "For now, download or copy the video's transcript and add it in the "
                "Notes tab, or upload it as a TXT file."
            ) from None
        if any(term in detail or term in error_type for term in (
            "transcriptsdisabled", "transcriptdisabled", "no transcript", "notranscript"
        )):
            raise ValueError(
                "This video doesn't appear to have an accessible transcript. "
                "Try another video with captions, or paste your notes in the Notes tab."
            ) from None
        raise ValueError(
            "Bite Learner couldn't retrieve this video's transcript. The video may not "
            "have captions available, or YouTube may be temporarily limiting access. "
            "Try another video, or add the transcript or your notes in the Notes tab."
        ) from None

    text = "\\n".join(
        f"[{int(s['start']//60):02d}:{int(s['start']%60):02d}] {s['text']}"
        for s in snippets
    )
    return text, f"YouTube video {video_id}; timestamps retained"


def youtube_playlist_videos(url):
    """Return video metadata for every entry in a YouTube playlist."""
    try:
        import yt_dlp
    except ImportError:
        raise ValueError(
            "Playlist importing is not available yet because a required component "
            "isn't installed. Please try again after the app updates."
        ) from None

    options = {
        "extract_flat": "in_playlist",
        "skip_download": True,
        "quiet": True,
        "no_warnings": True,
        "ignoreerrors": True,
    }
    try:
        with yt_dlp.YoutubeDL(options) as ydl:
            info = ydl.extract_info(url, download=False)
    except Exception:
        raise ValueError(
            "Bite Learner couldn't read this playlist. Check that the playlist is "
            "public or unlisted and that the link is correct."
        ) from None

    if not info:
        raise ValueError(
            "Bite Learner couldn't read this playlist. Check that it is public or unlisted."
        )

    videos = []
    for entry in info.get("entries") or []:
        if not entry or not entry.get("id"):
            continue
        video_id = entry["id"]
        videos.append({
            "id": video_id,
            "title": entry.get("title") or f"YouTube video {video_id}",
            "url": f"https://www.youtube.com/watch?v={video_id}",
        })
    if not videos:
        raise ValueError("No videos were found in that playlist.")
    return videos
