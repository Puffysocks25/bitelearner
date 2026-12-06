"""Account registration and persistent sign-in for Bite Learner."""
import hashlib
import hmac
import secrets
from datetime import datetime, timedelta, timezone

import streamlit as st
import extra_streamlit_components as stx

from .config import settings
from .db import Database

COOKIE_NAME = "bitelearner_session"


def _cookie_manager():
    cfg = settings()
    secret = cfg.get("AUTH_COOKIE_PASSWORD", "")
    if len(secret) < 32:
        st.error("Account sign-in needs AUTH_COOKIE_PASSWORD in Streamlit secrets (use a long random value of at least 32 characters).")
        st.stop()
    manager = stx.CookieManager(key="bitelearner_cookie_manager")
    if not manager.ready():
        st.stop()
    return manager


def _password_hash(password, salt=None):
    salt = salt or secrets.token_bytes(16)
    digest = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt, 310000)
    return salt.hex() + "$" + digest.hex()


def _password_matches(password, encoded):
    try:
        salt_hex, digest_hex = encoded.split("$", 1)
        candidate = _password_hash(password, bytes.fromhex(salt_hex)).split("$", 1)[1]
        return hmac.compare_digest(candidate, digest_hex)
    except (ValueError, TypeError):
        return False


def _issue_session(db, user_id):
    token = secrets.token_urlsafe(40)
    token_hash = hashlib.sha256(token.encode()).hexdigest()
    expires = datetime.now(timezone.utc) + timedelta(days=30)
    db.create_auth_session(user_id, token_hash, expires.isoformat())
    return token, expires


def authenticate():
    """Render sign-in/register and return the authenticated user, or stop."""
    db = Database()
    db.initialize()
    manager = _cookie_manager()
    token = manager.get(COOKIE_NAME)
    if token:
        user = db.user_for_session(hashlib.sha256(token.encode()).hexdigest())
        if user:
            st.session_state["bitelearner_user"] = user
            return user

    st.session_state.pop("bitelearner_user", None)
    st.title("🍪 Bite Learner")
    st.caption("Your own space to learn, practise and remember.")
    login_tab, signup_tab = st.tabs(["Log in", "Create account"])

    with login_tab:
        with st.form("account_login"):
            email = st.text_input("Email address", key="login_email").strip().lower()
            password = st.text_input("Password", type="password", key="login_password")
            submitted = st.form_submit_button("Log in", type="primary")
        if submitted:
            user = db.get_user_by_email(email)
            if user and _password_matches(password, user["password_hash"]):
                raw, expiry = _issue_session(db, user["id"])
                manager[COOKIE_NAME] = raw
                manager.save()
                st.session_state["bitelearner_user"] = user
                st.rerun()
            st.error("Email or password is incorrect.")

    with signup_tab:
        with st.form("account_signup"):
            name = st.text_input("Your name")
            email = st.text_input("Email address", key="signup_email").strip().lower()
            password = st.text_input("Create a password", type="password", key="signup_password")
            confirm = st.text_input("Confirm password", type="password")
            submitted = st.form_submit_button("Create my account", type="primary")
        if submitted:
            if not name.strip() or not email or "@" not in email:
                st.error("Enter your name and a valid email address.")
            elif len(password) < 10:
                st.error("Use a password with at least 10 characters.")
            elif password != confirm:
                st.error("The passwords do not match.")
            else:
                try:
                    user_id = db.create_user(name.strip(), email, _password_hash(password))
                    raw, expiry = _issue_session(db, user_id)
                    manager[COOKIE_NAME] = raw
                    manager.save()
                    st.session_state["bitelearner_user"] = {"id": user_id, "name": name.strip(), "email": email}
                    st.rerun()
                except ValueError as exc:
                    st.error(str(exc))
    st.info("Your account keeps your folders, lessons and progress separate from everyone else's.")
    st.stop()


def logout():
    manager = _cookie_manager()
    token = manager.get(COOKIE_NAME)
    if token:
        Database().revoke_auth_session(hashlib.sha256(token.encode()).hexdigest())
    manager.delete(COOKIE_NAME)
    manager.save()
    st.session_state.pop("bitelearner_user", None)
    st.rerun()
