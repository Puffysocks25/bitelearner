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

    # Playlists are not supported yet; explain that before trying transcript lookup.
    if "list" in query or parsed.path.rstrip("/").endswith("/playlist"):
        raise ValueError(
            "Playlist links aren't supported yet. Open the playlist, choose one video, "
            "and paste that video's link instead."
        )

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
