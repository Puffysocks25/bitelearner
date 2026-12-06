# Bite Learner 🍪

A Streamlit learning workspace for turning videos, documents and notes into small lessons, quizzes and study sessions.

## Run locally

```bash
python -m venv .venv
source .venv/bin/activate       # Windows: .venv\\Scripts\\activate
pip install -r requirements.txt
pip install -e .
mkdir -p .streamlit
# Create .streamlit/secrets.toml and add the credentials below.
streamlit run app.py
```

## Secrets

- `TURSO_DATABASE_URL` and `TURSO_AUTH_TOKEN` — required for persistent multi-user deployment.
- `GEMINI_API_KEY` — optional; enables AI lesson and question generation.
- `GEMINI_MODEL` — optional; defaults to `gemini-2.5-flash`.
- `APP_TIMEZONE` — optional; defaults to `Asia/Kolkata`.
- `TELEGRAM_BOT_TOKEN` and `TELEGRAM_CHAT_ID` — optional; notification integration is not yet wired into this build.

For Streamlit Community Cloud, add these values in the app's Secrets settings. Never commit secrets. The app falls back to local SQLite when Turso credentials are absent; local storage is for development only because it may be lost on restarts or redeploys.

## Accounts and password recovery

- Each person creates an account with a unique username and password. No email address is collected.
- Account recovery uses two security questions. Both answers are required to reset a password.
- Passwords and recovery answers are stored as salted PBKDF2 hashes. Repeated failed recovery attempts are temporarily rate-limited.
- Sign-in sessions last up to 30 days on the current browser. Users can log out from the sidebar.
- Each account has its own folders, sources, lessons, questions, reviews, attempts, XP and study history.
- Existing pre-account learning data is assigned to the first account created after the migration. Back up the database before deploying this migration.

## Current limitations

- YouTube import accepts individual video links and public/unlisted playlists. Playlist videos are processed in order; inaccessible videos are reported without stopping the rest. Caption retrieval tries the transcript API first and yt-dlp subtitle retrieval as a free fallback. YouTube may still block requests from cloud-hosted IP addresses, and videos without accessible captions cannot be imported automatically.
- The review scheduler currently uses a simple interval progression; the `fsrs` dependency is included but full FSRS card-state integration remains to be completed and must not be represented as active FSRS scheduling.
- Three-missed-day streak grace, scheduled Telegram notifications, database backup workflow and replay queue are not implemented in this build.
- The question grader uses conservative text matching; semantic grading is not implemented.

These limitations are documented deliberately rather than presented as completed features.
