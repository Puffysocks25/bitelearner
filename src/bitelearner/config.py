import os


def settings():
    values = {}
    try:
        import streamlit as st
        values.update(dict(st.secrets))
    except Exception:
        pass
    for key in ("APP_PASSWORD", "GEMINI_API_KEY", "GEMINI_MODEL", "APP_TIMEZONE", "TURSO_DATABASE_URL", "TURSO_AUTH_TOKEN", "TELEGRAM_BOT_TOKEN", "TELEGRAM_CHAT_ID"):
        if os.getenv(key):
            values[key] = os.environ[key]
    values.setdefault("GEMINI_MODEL", "gemini-2.5-flash")
    values.setdefault("APP_TIMEZONE", "Asia/Kolkata")
    return values
