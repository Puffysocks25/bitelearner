import streamlit as st
from bitelearner.db import Database
from bitelearner.ingest import extract_upload, youtube_transcript, youtube_playlist_videos
from urllib.parse import urlparse, parse_qs


def is_youtube_playlist(url):
    """Recognize playlist URLs locally so app startup doesn't depend on this export."""
    parsed = urlparse(url.strip())
    host = parsed.netloc.lower().removeprefix("www.")
    return (
        host in {"youtube.com", "m.youtube.com", "music.youtube.com"}
        and ("list" in parse_qs(parsed.query) or parsed.path.rstrip("/") == "/playlist")
    )
from bitelearner.learning import generate_lessons, build_session, grade_answer
from bitelearner.review import schedule_review
from bitelearner.config import settings

st.set_page_config(page_title="Bite Learner", page_icon="🍪", layout="wide")


from bitelearner.auth import authenticate, logout

user = authenticate()
db = Database(user_id=user["id"])

TOUR_STEPS = [
    ("1. Create your first folder",
     "Start here. Open Add material in the sidebar, choose the Folder tab, enter a name such as Python, Biology or Work, "
     "and select Create folder. A folder keeps all the material for one subject together."),
    ("2. Add something to learn",
     "Stay in Add material. Choose Video for a YouTube link, File for a PDF/DOCX/TXT/Markdown document, or Notes to paste your own notes. "
     "Choose the folder you just created. Bite Learner will turn the material into short lessons and practice questions."),
    ("3. Read your first learning bite",
     "Open Library in the sidebar. Choose a lesson in your folder and read the explanation. You can come back to it whenever you need."),
    ("4. Try a short practice session",
     "Open Today and choose Start a study session. Answer each question from memory, then select Check answer to see the result and explanation."),
    ("5. Now, what does review mean?",
     "Review means practising something you learned earlier so it stays in your memory. If you answer correctly, Bite Learner waits longer before showing it again. "
     "If you get it wrong, it brings the question back sooner. You do not need to manage the schedule yourself."),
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

if st.session_state.get("replay_tour"):
    st.session_state.pop("replay_tour", None)
    show_tour()

def go_to_add_material():
    st.session_state["main_navigation"] = "Add material"

with st.sidebar:
    st.title("🍪 Bite Learner")
    st.caption("Signed in as " + user["username"])
    page = st.radio("Navigate", ["Today", "Library", "Add material", "Progress", "Settings"], key="main_navigation")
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
            if st.form_submit_button("Import video or playlist"):
                if not url.strip():
                    st.warning("Paste a YouTube video or playlist link first.")
                else:
                    is_playlist = is_youtube_playlist(url.strip())
                    sid = db.ensure_subject(subject_name)
                    if is_playlist:
                        try:
                            videos = youtube_playlist_videos(url.strip())
                        except Exception as e:
                            st.error(str(e))
                        else:
                            imported = 0
                            skipped = 0
                            lesson_total = 0
                            failures = []
                            progress = st.progress(0, text=f"Found {len(videos)} videos. Checking your library…")
                            for index, video in enumerate(videos, start=1):
                                try:
                                    if db.source_exists(sid, "youtube", video["url"]):
                                        skipped += 1
                                    else:
                                        text, source_ref = youtube_transcript(video["url"])
                                        source_id = db.add_source(
                                            sid, "youtube", video["url"],
                                            f"{video['title']} · {source_ref}", text
                                        )
                                        lessons = generate_lessons(text, source_ref)
                                        db.save_lessons(source_id, lessons)
                                        imported += 1
                                        lesson_total += len(lessons)
                                except Exception as e:
                                    failures.append(f"{video['title']}: {e}")
                                progress.progress(
                                    index / len(videos),
                                    text=f"Processed {index} of {len(videos)} videos…"
                                )
                            progress.empty()
                            if imported or skipped:
                                st.success(
                                    f"Added {imported} new videos and {lesson_total} lessons. "
                                    f"Skipped {skipped} already in this folder."
                                )
                            if failures:
                                st.warning(
                                    f"{len(failures)} video(s) couldn't be imported. "
                                    "The other videos were still processed."
                                )
                                with st.expander("See videos that couldn't be imported"):
                                    for failure in failures:
                                        st.write("• " + failure)
                            if not imported and not failures:
                                st.info("All videos in this playlist are already in this folder.")
                            elif not imported and failures:
                                st.info(
                                    "No new videos were imported this time. YouTube may be "
                                    "limiting caption access from the app's hosting server."
                                )
                    else:
                        if db.source_exists(sid, "youtube", url.strip()):
                            st.info("This video is already in that folder.")
                        else:
                            with st.spinner("Finding captions and creating lessons…"):
                                try:
                                    text, source_ref = youtube_transcript(url.strip())
                                    source_id = db.add_source(sid, "youtube", url.strip(), source_ref, text)
                                    lessons = generate_lessons(text, source_ref)
                                    db.save_lessons(source_id, lessons)
                                    st.success(f"Imported {len(lessons)} lessons.")
                                except Exception as e:
                                    st.error(str(e))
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
    snapshot = db.onboarding_snapshot()
    deck = st.session_state.get("deck", [])

    # First-time experience: help the user create a learning space before
    # showing study, practice, or review controls.
    if snapshot["folders"] == 0:
        st.subheader("What would you like to learn?")
        st.write("Start with a topic. You can add a video, document or your own notes to it next.")
        st.markdown("### Create your first folder")
        with st.form("first_folder_form"):
            first_folder = st.text_input("What topic do you want to learn?", placeholder="e.g. Python, Biology, English")
            first_description = st.text_input("Optional: what would you like to focus on?")
            create_first_folder = st.form_submit_button("Create my first folder", type="primary")
        if create_first_folder:
            if first_folder.strip():
                db.add_subject(first_folder.strip(), first_description.strip())
                st.success("Folder created. Next, add a video, document or notes using Add material.")
                st.rerun()
            else:
                st.warning("Enter a topic name to create your folder.")

    elif snapshot["sources"] == 0:
        st.subheader("Your folder is ready")
        st.write("Now add something you want to learn. Bite Learner can turn a YouTube video, a document or your own notes into short lessons.")
        if st.button("Add learning material", type="primary", on_click=go_to_add_material):
            pass

    elif snapshot["lessons"] == 0:
        st.subheader("Your learning material is here")
        st.write("There aren't any lessons ready yet. Add or import material to create your first learning bites.")
        if st.button("Go to Add material", type="primary", on_click=go_to_add_material):
            pass

    else:
        st.subheader("Welcome back" if snapshot["attempts"] else "Your first lessons are ready")
        if snapshot["attempts"]:
            st.write("Continue learning, or practise something you've studied before.")
        else:
            st.write("Choose a lesson and start learning. You can practise it afterwards to help remember it.")
        if snapshot["attempts"]:
            due = db.due_reviews()
            weak = db.weak_lessons(focus)
            st.caption(f"{len(due)} lessons ready to revisit · {len(weak)} lessons to practise more")
        count = st.segmented_control("Questions in this practice session", [5, 10, 15], default=5)
        if st.button("Start learning" if not snapshot["attempts"] else "Start a practice session", type="primary"):
            deck = build_session(db, focus, int(count or 5))
            if not deck:
                st.info("There are no practice questions available yet. Open your Library to read a lesson first.")
            else:
                st.session_state.deck = deck
                st.session_state.position = 0
                st.session_state.session_answers = []
                st.session_state.pop("last_result", None)
                st.rerun()

        deck = st.session_state.get("deck", [])
        if deck:
            pos = st.session_state.position
            if pos >= len(deck):
                st.success("You've finished this practice session. Nice work!")
                st.metric("XP earned", sum(a["xp"] for a in st.session_state.session_answers))
                if st.button("Finish session"):
                    db.log_session(len(deck), sum(a["xp"] for a in st.session_state.session_answers))
                    st.session_state.pop("deck", None)
                    st.session_state.pop("last_result", None)
                    st.rerun()
            else:
                q = deck[pos]
                st.progress((pos + 1) / len(deck), text=f"Question {pos + 1} of {len(deck)}")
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
                    st.info(("That's right!" if correct else "Not quite. Here's an explanation to help you learn.") + ("\\n\\n" + explanation if explanation else ""))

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
