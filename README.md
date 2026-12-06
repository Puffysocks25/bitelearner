# Bite Learner 🍪

A Streamlit learning workspace for turning videos, documents and notes into small lessons, quizzes and review sessions.

## Run locally

```bash
python -m venv .venv
source .venv/bin/activate       # Windows: .venv\\Scripts\\activate
pip install -r requirements.txt
pip install -e .
# Create .streamlit/secrets.toml and add your database credentials below.
# Add GEMINI_API_KEY for AI generation.
streamlit run app.py
```

Bite Learner now uses individual username/password accounts. For reliable multi-user use on Streamlit Community Cloud, configure the Turso credentials below; local SQLite is intended only for development because its data may be lost on restarts or redeploys. Never commit secrets.

## Secrets

- `TURSO_DATABASE_URL` and `TURSO_AUTH_TOKEN` (required for persistent multi-user deployment)
- `GEMINI_API_KEY` (optional; enables AI lesson and question generation)
- `GEMINI_API_KEY` (optional; enables AI lesson and question generation)
- `GEMINI_MODEL` (optional; defaults to `gemini-2.5-flash`)
- `APP_TIMEZONE` (defaults to `Asia/Kolkata`)
- `TURSO_DATABASE_URL` and `TURSO_AUTH_TOKEN` (optional)
- `TELEGRAM_BOT_TOKEN` and `TELEGRAM_CHAT_ID` (optional; notification integration not yet wired into this build)

## Accounts and password recovery\n\n- Each person creates an account with a unique username and password; no email address is collected.\n- Account recovery uses two security questions. Both answers are required to reset a password. Passwords and recovery answers are stored as salted PBKDF2 hashes, and repeated failed recovery attempts are temporarily rate-limited.\n- Sign-in sessions last up to 30 days on the current browser. Users can log out from the sidebar.\n- Each account has its own folders, sources, lessons, questions, reviews, attempts, XP and study history.\n- Existing pre-account learning data is assigned to the first account created after the migration. Back up the database before deploying this migration.\n\n## Current limitations

- YouTube import supports individual videos with available transcripts; playlist expansion is not implemented.
- The review scheduler currently uses a simple interval progression; the `fsrs` dependency is included but full FSRS card-state integration remains to be completed and must not be represented as active FSRS scheduling.
- Three-missed-day streak grace, scheduled Telegram notifications, database backup workflow and replay queue are not implemented in this build.
- The question grader uses conservative text matching; semantic grading is not implemented.

These limitations are documented deliberately rather than presented as completed features.
