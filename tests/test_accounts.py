from bitelearner.db import Database


def test_accounts_keep_learning_data_separate(tmp_path):
    path = str(tmp_path / "accounts.db")
    setup = Database(path=path)
    setup.initialize()
    first = setup.create_user("alice", "password-hash-a", "Question A", "answer-hash-a", "Question B", "answer-hash-b")
    second = setup.create_user("bob", "password-hash-b", "Question A", "answer-hash-c", "Question B", "answer-hash-d")

    alice = Database(path=path, user_id=first)
    bob = Database(path=path, user_id=second)
    alice.initialize()
    bob.initialize()

    folder_id = alice.ensure_subject("Python")
    source_id = alice.add_source(folder_id, "notes", "Python notes", "local notes", "Python is a programming language.")
    alice.save_lessons(source_id, [{
        "title": "Python basics",
        "body": "Python is a programming language.",
        "source_ref": "local notes",
        "questions": [{
            "kind": "short",
            "prompt": "What is Python?",
            "answer": "A programming language",
            "choices": [],
            "explanation": "Python is a programming language."
        }]
    }])

    # Two different accounts can independently create folders with the same name.
    assert bob.ensure_subject("Python") != folder_id
    assert len(alice.lessons()) == 1
    assert bob.lessons() == []
    assert alice.stats()["lessons"] == 1
    assert bob.stats() == {"xp": 0, "attempts": 0, "lessons": 0}
    assert bob.new_questions() == []


def test_password_reset_revokes_existing_sessions(tmp_path):
    path = str(tmp_path / "sessions.db")
    db = Database(path=path)
    db.initialize()
    user_id = db.create_user("learner", "password-hash", "Question A", "answer-a", "Question B", "answer-b")
    db.create_auth_session(user_id, "opaque-token-hash", "2999-01-01T00:00:00+00:00")
    assert db.user_for_session("opaque-token-hash")["username"] == "learner"
    db.reset_user_password(user_id, "new-password-hash")
    assert db.user_for_session("opaque-token-hash") is None


def test_recovery_attempts_lock_after_five_failures(tmp_path):
    db = Database(path=str(tmp_path / "recovery.db"))
    db.initialize()
    db.create_user("learner", "password-hash", "Question A", "answer-a", "Question B", "answer-b")
    assert not db.recovery_locked("learner")
    for _ in range(5):
        db.record_recovery_failure("learner")
    assert db.recovery_locked("learner")
    db.clear_recovery_failures("learner")
    assert not db.recovery_locked("learner")
