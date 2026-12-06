import streamlit as st
from bitelearner.db import Database
from bitelearner.ingest import extract_upload, youtube_transcript
from bitelearner.learning import generate_lessons, build_session, grade_answer
from bitelearner.review import schedule_review
from bitelearner.config import settings

st.set_page_config(page_title="Bite Learner", page_icon="🍪", layout="wide")


from bitelearner.auth import authenticate, logout

user = authenticate()
db = Database(user_id=user["id"])

TOUR_STEPS = [
    ("1. Start with something you want to learn",
     "Open Add material. Choose Video for a YouTube link, File for a PDF/DOCX/TXT/Markdown file, or Notes to paste your own material. "
     "Choose or create a folder so related topics stay together. Bite Learner turns the material into short lessons and practice questions."),
    ("2. Read a learning bite",
     "Open Library and choose a lesson. Read the explanation first. You can return to it whenever you need; nothing disappears after a study session."),
    ("3. Practise from memory",
     "Go to Today and select Start a study session. Read each question, answer without looking at the lesson, then choose Check answer. "
     "You will see whether your answer matched and any explanation saved with that question."),
    ("4. What 'review' actually means",
     "A review is a chance to retrieve something you learned earlier, before you forget it. A correct answer moves that question further into the future; "
     "an incorrect answer marks the lesson as needing more practice and schedules it sooner. The schedule is a helpful guide, not a deadline."),
    ("5. Track progress — or just keep learning",
     "Progress shows your XP, answered questions and lesson count. Library keeps your material. Settings lets you replay this guide. "
     "If your library is empty, start at Add material; review questions appear after you have imported or added learning content."),
]

def show_tour():
    if "tour_step" not in st.session_state:
        st.session_state.tour_step = 0
    step = st.session_state.tour_step
    @st.dialog("Welcome to Bite Learner")
    def tour_dialog():
        heading, body = TOUR_STEPS[step]
        st.caption(f"Getting started · {step + 1} of {len(TOUR_STEPS)}")
        st.subheader(heading)
        st.write(body)
        left, right = st.columns(2)
        with left:
            if st.button("Skip tour", use_container_width=True):
                db.complete_tour(user["id"])
                st.session_state.pop("tour_step", None)
                st.rerun()
        with right:
            label = "Finish" if step == len(TOUR_STEPS) - 1 else "Next"
            if st.button(label, type="primary", use_container_width=True):
                if step == len(TOUR_STEPS) - 1:
                    db.complete_tour(user["id"])
                    st.session_state.pop("tour_step", None)
                else:
                    st.session_state.tour_step = step + 1
                st.rerun()
    tour_dialog()

if not db.tour_completed(user["id"]) or st.session_state.get("replay_tour"):
    st.session_state.pop("replay_tour", None)
    show_tour()

with st.sidebar:
    st.title("🍪 Bite Learner")
    st.caption("Signed in as " + user["username"])
    page = st.radio("Navigate", ["Today", "Library", "Add material", "Progress", "Settings"])
    if st.button("Log out", use_container_width=True):
        logout()
    st.divider()
    subjects = db.subjects()
    focus = st.selectbox("Focus folder", ["All subjects"] + [s["name"] for s in subjects])

st.title(page)
PAGE_HELP = {
    "Today": "Your starting point: continue learning, practise what is due, or explore new material. Nothing is locked.",
    "Library": "Browse the lessons you have created, organised by folder.",
    "Add material": "Create a folder or bring in a video, document or notes to make learning bites.",
    "Progress": "See your XP, practice activity and completed learning.",
    "Settings": "Manage your learning preferences and replay the getting-started guide."
}
with st.popover("What is this page for?"):
    st.write(PAGE_HELP[page])

if page == "Add material":
    st.write("Add a folder, video, document or your own notes.")
    tab_folder, tab_video, tab_file, tab_notes = st.tabs(["📁 Folder", "▶️ Video", "📄 File", "✍️ Notes"])
    with tab_folder:
        with st.form("folder_form"):
            name = st.text_input("Folder / subject name", placeholder="e.g. Linux")
            description = st.text_input("What are you learning?")
            if st.form_submit_button("Create folder"):
                if name.strip():
                    db.add_subject(name.strip(), description.strip())
                    st.success("Folder created")
                    st.rerun()
    with tab_video:
        with st.form("video_form"):
            url = st.text_input("YouTube video or playlist URL")
            subject_name = st.selectbox("Save in folder", [s["name"] for s in subjects] or ["General"])
            if st.form_submit_button("Import video"):
                with st.spinner("Fetching transcript and creating lessons…"):
                    try:
                        text, source_ref = youtube_transcript(url)
                        sid = db.ensure_subject(subject_name)
                        source_id = db.add_source(sid, "youtube", url, source_ref, text)
                        lessons = generate_lessons(text, source_ref)
                        db.save_lessons(source_id, lessons)
                        st.success(f"Imported {len(lessons)} lessons.")
                    except Exception as e:
                        st.error(f"Import failed: {e}")
    with tab_file:
        upload = st.file_uploader("Upload PDF, DOCX, Markdown or TXT", type=["pdf", "docx", "md", "txt"])
        subject_name = st.selectbox("File folder", [s["name"] for s in subjects] or ["General"], key="file_subject")
        if upload and st.button("Import file"):
            with st.spinner("Reading file and creating lessons…"):
                try:
                    text, ref = extract_upload(upload)
                    sid = db.ensure_subject(subject_name)
                    source_id = db.add_source(sid, upload.type or "file", upload.name, ref, text)
                    lessons = generate_lessons(text, ref)
                    db.save_lessons(source_id, lessons)
                    st.success(f"Imported {len(lessons)} lessons.")
                except Exception as e:
                    st.error(f"Import failed: {e}")
    with tab_notes:
        with st.form("notes_form"):
            title = st.text_input("Notes title")
            notes = st.text_area("Paste notes", height=220)
            subject_name = st.selectbox("Notes folder", [s["name"] for s in subjects] or ["General"], key="notes_subject")
            if st.form_submit_button("Turn notes into lessons"):
                if notes.strip():
                    with st.spinner("Creating lessons…"):
                        sid = db.ensure_subject(subject_name)
                        source_id = db.add_source(sid, "notes", title or "Pasted notes", "User-provided notes", notes)
                        lessons = generate_lessons(notes, "User-provided notes")
                        db.save_lessons(source_id, lessons)
                        st.success(f"Created {len(lessons)} lessons.")

elif page == "Library":
    lessons = db.lessons(focus)
    if not lessons:
        st.info("Your library is empty. Add a folder, video, file or notes to begin.")
    for lesson in lessons:
        with st.expander(f"{lesson['title']} · {lesson['subject']}"):
            st.markdown(lesson["body"])
            st.caption(f"Source: {lesson['source_ref']}")
            st.write(f"Questions: {db.question_count(lesson['id'])}")

elif page == "Today":
    st.subheader("Make a little progress today")
    st.write("Pick up where you left off, practise what is due, or explore something new. Your review plan guides you; it never blocks you.")
    due = db.due_reviews()
    weak = db.weak_lessons(focus)
    new = db.new_lessons(focus)
    count = st.segmented_control("Questions in this study session", [15, 20, 25], default=15)
    if st.button("Start a study session", type="primary"):
        deck = build_session(db, focus, int(count or 15))
        st.session_state.deck = deck
        st.session_state.position = 0
        st.session_state.session_answers = []
        st.rerun()
    st.caption(f"Ready to mix {len(due)} due reviews, {len(weak)} weak lessons and {len(new)} new lessons.")
    deck = st.session_state.get("deck", [])
    if deck:
        pos = st.session_state.position
        if pos >= len(deck):
            st.success("Study session complete! Nice work.")
            st.metric("XP earned", sum(a["xp"] for a in st.session_state.session_answers))
            if st.button("Finish session"):
                db.log_session(len(deck), sum(a["xp"] for a in st.session_state.session_answers))
                st.session_state.pop("deck", None)
                st.rerun()
        else:
            q = deck[pos]
            st.progress((pos + 1) / len(deck), text=f"Question {pos + 1} of {len(deck)} · Combo {st.session_state.get('combo', 0)}")
            st.subheader(q["prompt"])
            if q["kind"] == "mcq" and q.get("choices"):
                answer = st.radio("Choose an answer", q["choices"], key=f"ans_{pos}")
            else:
                answer = st.text_area("Your answer", key=f"ans_{pos}")
            if st.button("Check answer", type="primary"):
                correct = grade_answer(q, answer)
                combo = st.session_state.get("combo", 0)
                combo = combo + 1 if correct else 0
                st.session_state.combo = combo
                xp = (10 + min(combo, 5) * 2) if correct else 0
                db.record_attempt(q, answer, correct, xp)
                if q.get("review_id"):
                    schedule_review(db, q["review_id"], correct)
                st.session_state.session_answers.append({"correct": correct, "xp": xp})
                st.session_state.last_result = (correct, q.get("explanation", ""), answer)
                st.session_state.position += 1
                st.rerun()
            if st.session_state.get("last_result"):
                correct, explanation, _ = st.session_state.last_result
                st.info(("Correct!" if correct else "Not quite. Review this concept.") + ("\n\n" + explanation if explanation else ""))
    else:
        st.info("Start a study session whenever you are ready. Reviews are suggestions; you can always explore new lessons.")

elif page == "Progress":
    stats = db.stats()
    c1, c2, c3 = st.columns(3)
    c1.metric("Total XP", stats["xp"])
    c2.metric("Questions answered", stats["attempts"])
    c3.metric("Lessons", stats["lessons"])
    st.subheader("Recent activity")
    st.dataframe(db.recent_activity(), use_container_width=True, hide_index=True)

elif page == "Settings":
    st.subheader("Your learning space")
    if st.button("Replay the getting-started tour"):
        st.session_state.replay_tour = True
        st.rerun()
    st.write("**AI model:**", settings().get("GEMINI_MODEL", "gemini-2.5-flash"))
    st.write("**Timezone:**", settings().get("APP_TIMEZONE", "Asia/Kolkata"))
    st.caption("Telegram notifications are optional and are configured through Streamlit secrets.")
