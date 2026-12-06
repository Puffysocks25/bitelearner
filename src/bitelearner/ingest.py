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
    parsed=urlparse(url)
    if "youtu.be" in parsed.netloc: video_id=parsed.path.strip("/")
    else: video_id=parse_qs(parsed.query).get("v",[None])[0]
    if not video_id: raise ValueError("Could not identify a YouTube video ID. For now, import videos individually; playlist URLs are not yet supported.")
    from youtube_transcript_api import YouTubeTranscriptApi
    api=YouTubeTranscriptApi()
    try:
        transcript=api.fetch(video_id)
        snippets=transcript.to_raw_data()
    except Exception as e:
        raise ValueError(f"Transcript unavailable for this video: {e}")
    text="\n".join(f"[{int(s['start']//60):02d}:{int(s['start']%60):02d}] {s['text']}" for s in snippets)
    return text, f"YouTube video {video_id}; timestamps retained"
