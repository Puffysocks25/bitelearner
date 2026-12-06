import json, re
from .config import settings

SYSTEM = """Create source-grounded learning material. Return valid JSON only with {lessons:[{title,body,source_ref,questions:[{kind,prompt,answer,choices,explanation}]}]}. Make 1-5 coherent lessons based on topic boundaries, not fixed time. Make up to 12 varied questions per lesson using mcq, short, fill, predict, bug, explain. Every answer must be supported by the supplied source. Include choices for mcq. Never invent citations."""


def _fallback(text, source_ref):
    chunks=[x.strip() for x in re.split(r"\n\s*\n",text) if len(x.strip())>100]
    if not chunks: chunks=[text.strip()]
    lessons=[]
    for i,chunk in enumerate(chunks[:8]):
        title="Learning bite " + str(i+1)
        sentence=chunk[:220].replace("\n"," ")
        lessons.append({"title":title,"body":chunk,"source_ref":source_ref,"questions":[{"kind":"short","prompt":"What is the main idea of this section?","answer":sentence,"choices":[],"explanation":"Use the source section to support your answer."}]})
    return lessons


def generate_lessons(text, source_ref="Source"):
    cfg=settings()
    if not cfg.get("GEMINI_API_KEY"):
        return _fallback(text,source_ref)
    from google import genai
    client=genai.Client(api_key=cfg["GEMINI_API_KEY"])
    model=cfg.get("GEMINI_MODEL","gemini-2.5-flash")
    # Preserve the entire source by splitting into bounded input windows; each window keeps its source label.
    windows=[text[i:i+24000] for i in range(0,len(text),24000)]
    lessons=[]
    for idx,window in enumerate(windows):
        prompt=f"{SYSTEM}\nSource reference: {source_ref}\nSource part {idx+1}/{len(windows)}:\n{window}"
        response=client.models.generate_content(model=model,contents=prompt)
        raw=response.text or ""
        raw=re.sub(r"^```(?:json)?\s*|\s*```$","",raw.strip())
        data=json.loads(raw)
        for item in data.get("lessons",[]):
            if item.get("title") and item.get("body") and item.get("questions"):
                item["source_ref"]=item.get("source_ref") or source_ref
                item["questions"]=item["questions"][:12]
                lessons.append(item)
    return lessons or _fallback(text,source_ref)


def build_session(db, focus, size):
    due=db.due_questions(focus); weak=db.weak_questions(focus); new=db.new_questions(focus)
    # Round-robin across categories to interleave learning and retrieval.
    buckets=[due,weak,new]; deck=[]; seen=set()
    while len(deck)<size and any(buckets):
        for bucket in buckets:
            while bucket and bucket[0]["id"] in seen: bucket.pop(0)
            if bucket and len(deck)<size:
                q=bucket.pop(0); seen.add(q["id"]); deck.append(q)
    return deck


def grade_answer(question, answer):
    expected=str(question.get("answer","")).strip().casefold()
    actual=str(answer).strip().casefold()
    if not actual: return False
    if question.get("kind")=="mcq": return actual==expected
    # Conservative text matching: accept exact answer or a substantial answer phrase.
    return actual==expected or (len(expected)>12 and expected in actual)
