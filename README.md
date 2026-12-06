# Bite Learner 🍪

A Streamlit learning workspace for turning videos, documents and notes into small lessons, quizzes and review sessions.

## Run locally

```bash
python -m venv .venv
source .venv/bin/activate       # Windows: .venv\\Scripts\\activate
pip install -r requirements.txt
pip install -e .
cp .streamlit/secrets.toml.example .streamlit/secrets.toml
# Edit secrets.toml and set APP_PASSWORD; add GEMINI_API_KEY for AI generation.
streamlit run app.py
```

The app falls back to local SQLite when Turso credentials are not supplied. For Streamlit Cloud, configure secrets in the app settings; do not commit secrets. Telegram credentials are optional. The AI key is optional for local fallback lesson generation.

## Secrets

- `APP_PASSWORD` (required)
- `GEMINI_API_KEY` (optional; enables AI lesson and question generation)
- `GEMINI_MODEL` (optional; defaults to `gemini-2.5-flash`)
- `APP_TIMEZONE` (defaults to `Asia/Kolkata`)
- `TURSO_DATABASE_URL` and `TURSO_AUTH_TOKEN` (optional)
- `TELEGRAM_BOT_TOKEN` and `TELEGRAM_CHAT_ID` (optional; notification integration not yet wired into this build)

## Current limitations

- YouTube import supports individual videos with available transcripts; playlist expansion is not implemented.
- The review scheduler currently uses a simple interval progression; the `fsrs` dependency is included but full FSRS card-state integration remains to be completed and must not be represented as active FSRS scheduling.
- Three-missed-day streak grace, scheduled Telegram notifications, database backup workflow and replay queue are not implemented in this build.
- The question grader uses conservative text matching; semantic grading is not implemented.

These limitations are documented deliberately rather than presented as completed features.
