"""Username/password accounts with security-question recovery."""
import hashlib
import hmac
import secrets
import unicodedata
from datetime import datetime, timedelta, timezone

import streamlit as st
import extra_streamlit_components as stx

from .db import Database

COOKIE_NAME = "bitelearner_session"
QUESTIONS = [
    "What was the name of your first school?",
    "What was the name of your first pet?",
    "In which city were you born?",
    "What was your childhood nickname?",
    "What was the first concert you attended?",
    "What is the name of a memorable teacher?",
]


def _cookie_manager():
    return stx.CookieManager(key="bitelearner_cookie_manager")


def _normalise(value):
    return unicodedata.normalize("NFKC", value).strip().casefold()


def _hash_secret(value, salt=None):
    salt = salt or secrets.token_bytes(16)
    digest = hashlib.pbkdf2_hmac("sha256", value.encode("utf-8"), salt, 310000)
    return salt.hex() + "$" + digest.hex()


def _hash_answer(value):
    return _hash_secret(_normalise(value))


def _matches(value, encoded, normalise=False):
    try:
        salt_hex, expected = encoded.split("$", 1)
        actual = _hash_secret(_normalise(value) if normalise else value, bytes.fromhex(salt_hex)).split("$", 1)[1]
        return hmac.compare_digest(actual, expected)
    except (ValueError, TypeError, AttributeError):
        return False


def _issue_session(db, user_id):
    token = secrets.token_urlsafe(48)
    expires = datetime.now(timezone.utc) + timedelta(days=30)
    db.create_auth_session(user_id, hashlib.sha256(token.encode()).hexdigest(), expires.isoformat())
    return token, expires


def authenticate():
    # Avoid opening a database connection or running schema migrations on
    # every Streamlit rerun once this browser session is already authenticated.
    session_user = st.session_state.get("bitelearner_authenticated_user")
    if session_user:
        return session_user

    db = Database()
    if not st.session_state.get("bitelearner_db_initialized"):
        db.initialize()
        st.session_state["bitelearner_db_initialized"] = True

    manager = _cookie_manager()
    token = manager.get(COOKIE_NAME)
    if token:
        user = db.user_for_session(hashlib.sha256(token.encode()).hexdigest())
        if user:
            return user

    st.title("🍪 Bite Learner")
    st.caption("Your own space to learn, practise and remember.")
    if not db.remote:
        st.warning("The app is using local storage. Configure TURSO_DATABASE_URL and TURSO_AUTH_TOKEN in Streamlit secrets before inviting other people; local storage may be lost when the app restarts.")
    login_tab, signup_tab, recovery_tab = st.tabs(["Log in", "Create account", "Forgot password?"])

    with login_tab:
        with st.form("account_login"):
            username = st.text_input("Username").strip()
            password = st.text_input("Password", type="password")
            submitted = st.form_submit_button("Log in", type="primary")
        if submitted:
            user = db.get_user_by_username(username)
            if user and _matches(password, user["password_hash"]):
                raw, expiry = _issue_session(db, user["id"])
                st.session_state["bitelearner_authenticated_user"] = {
                    "id": user["id"], "username": user["username"]
                }
                manager.set(COOKIE_NAME, raw, expires_at=expiry, secure=True, same_site="strict", key="set_bitelearner_session")
                st.rerun()
            st.error("Username or password is incorrect.")

    with signup_tab:
        with st.form("account_signup"):
            username = st.text_input("Choose a username", key="signup_username").strip()
            password = st.text_input("Create a password", type="password", key="signup_password")
            confirm = st.text_input("Confirm password", type="password")
            st.caption("Choose two questions only you can answer. Avoid answers others could easily guess.")
            q1 = st.selectbox("Security question 1", QUESTIONS, key="signup_q1")
            a1 = st.text_input("Your answer 1", key="recovery_a1")
            q2_options = [q for q in QUESTIONS if q != q1]
            q2 = st.selectbox("Security question 2", q2_options, key="signup_q2")
            a2 = st.text_input("Your answer 2", key="recovery_a2")
            submitted = st.form_submit_button("Create account", type="primary")
        if submitted:
            if len(username) < 3 or not all(ch.isalnum() or ch in "._-" for ch in username):
                st.error("Use a username of at least 3 characters (letters, numbers, dot, underscore or hyphen).")
            elif len(password) < 10:
                st.error("Use a password with at least 10 characters.")
            elif password != confirm:
                st.error("The passwords do not match.")
            elif not a1.strip() or not a2.strip():
                st.error("Please answer both security questions.")
            else:
                try:
                    user_id = db.create_user(username, _hash_secret(password), q1, _hash_answer(a1), q2, _hash_answer(a2))
                    raw, expiry = _issue_session(db, user_id)
                    st.session_state["bitelearner_authenticated_user"] = {
                        "id": user_id, "username": username
                    }
                    manager.set(COOKIE_NAME, raw, expires_at=expiry, secure=True, same_site="strict", key="set_bitelearner_session")
                    st.rerun()
                except ValueError as exc:
                    st.error(str(exc))

    with recovery_tab:
        username = st.text_input("Username", key="recovery_username").strip()
        if st.button("Find my account"):
            if username and db.recovery_locked(username):
                st.error("Too many recovery attempts. Please wait 15 minutes before trying again.")
            else:
                user = db.recovery_data(username) if username else None
                if user:
                    st.session_state["recovery_user_id"] = user["id"]
                    st.session_state["recovery_username"] = user["username"]
                    st.session_state["recovery_q1"] = user["recovery_question_1"]
                    st.session_state["recovery_q2"] = user["recovery_question_2"]
                else:
                    st.error("Account not found.")
        if st.session_state.get("recovery_user_id"):
            with st.form("reset_password_form"):
                st.write(st.session_state["recovery_q1"])
                answer1 = st.text_input("Answer 1", type="password")
                st.write(st.session_state["recovery_q2"])
                answer2 = st.text_input("Answer 2", type="password")
                new_password = st.text_input("New password", type="password")
                confirm_new = st.text_input("Confirm new password", type="password")
                reset = st.form_submit_button("Reset password", type="primary")
            if reset:
                record = db.recovery_data_by_id(st.session_state["recovery_user_id"])
                username_for_recovery = record["username"] if record else st.session_state.get("recovery_username", "")
                locked = db.recovery_locked(username_for_recovery)
                valid = record and not locked and _matches(answer1, record["recovery_answer_hash_1"], normalise=True) and _matches(answer2, record["recovery_answer_hash_2"], normalise=True)
                if locked:
                    st.error("Too many recovery attempts. Please wait 15 minutes before trying again.")
                elif not valid:
                    db.record_recovery_failure(username_for_recovery)
                    st.error("The answers don't match. Please try again.")
                elif len(new_password) < 10:
                    st.error("Use a password with at least 10 characters.")
                elif new_password != confirm_new:
                    st.error("The passwords do not match.")
                else:
                    db.clear_recovery_failures(username_for_recovery)
                    db.reset_user_password(record["id"], _hash_secret(new_password))
                    st.session_state.pop("recovery_user_id", None)
                    st.session_state.pop("recovery_username", None)
                    st.success("Password reset. You can now log in.")
    st.info("Your learning folders and progress belong to your account. You stay signed in on this device.")
    st.stop()


def logout():
    st.session_state.pop("bitelearner_authenticated_user", None)
    manager = _cookie_manager()
    token = manager.get(COOKIE_NAME)
    if token:
        Database().revoke_auth_session(hashlib.sha256(token.encode()).hexdigest())
    manager.delete(COOKIE_NAME, key="delete_bitelearner_session")
    st.rerun()
