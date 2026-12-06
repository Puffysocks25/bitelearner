import hashlib
import sqlite3
from datetime import datetime, timezone


SCHEMA = """
CREATE TABLE IF NOT EXISTS users(
 id INTEGER PRIMARY KEY, username TEXT NOT NULL UNIQUE, password_hash TEXT NOT NULL,
 recovery_question_1 TEXT NOT NULL, recovery_answer_hash_1 TEXT NOT NULL,
 recovery_question_2 TEXT NOT NULL, recovery_answer_hash_2 TEXT NOT NULL,
 tour_completed INTEGER NOT NULL DEFAULT 0, created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS auth_sessions(
 id INTEGER PRIMARY KEY, user_id INTEGER NOT NULL, token_hash TEXT NOT NULL UNIQUE,
 expires_at TEXT NOT NULL, created_at TEXT NOT NULL,
 FOREIGN KEY(user_id) REFERENCES users(id) ON DELETE CASCADE
);
CREATE TABLE IF NOT EXISTS subjects(
 id INTEGER PRIMARY KEY, user_id INTEGER NOT NULL, name TEXT NOT NULL,
 description TEXT DEFAULT '', UNIQUE(user_id,name),
 FOREIGN KEY(user_id) REFERENCES users(id)
);
CREATE TABLE IF NOT EXISTS sources(
 id INTEGER PRIMARY KEY, user_id INTEGER NOT NULL, subject_id INTEGER NOT NULL,
 kind TEXT, title TEXT, source_ref TEXT, content TEXT, content_hash TEXT, created_at TEXT,
 FOREIGN KEY(user_id) REFERENCES users(id), FOREIGN KEY(subject_id) REFERENCES subjects(id)
);
CREATE TABLE IF NOT EXISTS ingestion_jobs(
 id INTEGER PRIMARY KEY, user_id INTEGER NOT NULL, source_id INTEGER, status TEXT, error TEXT, created_at TEXT,
 FOREIGN KEY(user_id) REFERENCES users(id)
);
CREATE TABLE IF NOT EXISTS lessons(
 id INTEGER PRIMARY KEY, user_id INTEGER NOT NULL, source_id INTEGER NOT NULL,
 title TEXT, body TEXT, source_ref TEXT, created_at TEXT,
 FOREIGN KEY(user_id) REFERENCES users(id), FOREIGN KEY(source_id) REFERENCES sources(id)
);
CREATE TABLE IF NOT EXISTS questions(
 id INTEGER PRIMARY KEY, user_id INTEGER NOT NULL, lesson_id INTEGER NOT NULL,
 kind TEXT, prompt TEXT, answer TEXT, choices TEXT, explanation TEXT,
 FOREIGN KEY(user_id) REFERENCES users(id), FOREIGN KEY(lesson_id) REFERENCES lessons(id)
);
CREATE TABLE IF NOT EXISTS question_attempts(
 id INTEGER PRIMARY KEY, user_id INTEGER NOT NULL, question_id INTEGER,
 answer TEXT, correct INTEGER, xp INTEGER, created_at TEXT,
 FOREIGN KEY(user_id) REFERENCES users(id)
);
CREATE TABLE IF NOT EXISTS review_cards(
 id INTEGER PRIMARY KEY, user_id INTEGER NOT NULL, lesson_id INTEGER UNIQUE,
 due_at TEXT, interval_days INTEGER DEFAULT 1, repetitions INTEGER DEFAULT 0, lapses INTEGER DEFAULT 0,
 FOREIGN KEY(user_id) REFERENCES users(id), FOREIGN KEY(lesson_id) REFERENCES lessons(id)
);
CREATE TABLE IF NOT EXISTS study_sessions(
 id INTEGER PRIMARY KEY, user_id INTEGER NOT NULL, questions INTEGER, xp INTEGER, created_at TEXT,
 FOREIGN KEY(user_id) REFERENCES users(id)
);
"""


class _CompatRow:
    """SQLite-Row-like wrapper for libsql tuple results."""

    def __init__(self, columns, values):
        self._columns = tuple(columns)
        self._values = tuple(values)
        self._index = {name: i for i, name in enumerate(self._columns)}

    def __getitem__(self, key):
        if isinstance(key, str):
            key = self._index[key]
        return self._values[key]

    def __iter__(self):
        return iter(self._values)

    def __len__(self):
        return len(self._values)

    def keys(self):
        return list(self._columns)


class _CompatCursor:
    """Expose libsql cursor rows using sqlite3.Row-compatible access."""

    def __init__(self, cursor):
        self._cursor = cursor
        description = cursor.description or ()
        self._columns = [column[0] for column in description]

    @property
    def lastrowid(self):
        return self._cursor.lastrowid

    @property
    def rowcount(self):
        return self._cursor.rowcount

    @property
    def description(self):
        return self._cursor.description

    def _wrap(self, row):
        return _CompatRow(self._columns, row) if row is not None else None

    def fetchone(self):
        return self._wrap(self._cursor.fetchone())

    def fetchall(self):
        return [self._wrap(row) for row in self._cursor.fetchall()]

    def fetchmany(self, size=None):
        rows = self._cursor.fetchmany() if size is None else self._cursor.fetchmany(size)
        return [self._wrap(row) for row in rows]

    def __iter__(self):
        while True:
            row = self.fetchone()
            if row is None:
                break
            yield row


class _LibsqlCompatConnection:
    """Adapt libsql's tuple rows to the sqlite3.Row interface used by the app."""

    def __init__(self, connection):
        self._connection = connection

    def execute(self, sql, parameters=()):
        return _CompatCursor(self._connection.execute(sql, parameters))

    def executemany(self, sql, parameters):
        return _CompatCursor(self._connection.executemany(sql, parameters))

    def commit(self):
        return self._connection.commit()

    def rollback(self):
        return self._connection.rollback()

    def close(self):
        return self._connection.close()


class Database:
    def __init__(self, path=None, user_id=None):
        self.path = path or "bitelearner.db"
        self.user_id = user_id
        self.remote = False
        self.conn = None
        try:
            from .config import settings
            cfg = settings()
            if cfg.get("TURSO_DATABASE_URL") and cfg.get("TURSO_AUTH_TOKEN"):
                import libsql
                raw_conn = libsql.connect(database=cfg["TURSO_DATABASE_URL"], auth_token=cfg["TURSO_AUTH_TOKEN"])
                self.conn = _LibsqlCompatConnection(raw_conn)
                self.remote = True
        except Exception:
            self.conn = None
        if self.conn is None:
            self.conn = sqlite3.connect(self.path, check_same_thread=False)
        if not self.remote:
            self.conn.row_factory = sqlite3.Row
        self.conn.execute("PRAGMA foreign_keys=ON")

    def initialize(self):
        # Upgrade the former single-user schema in place without discarding existing content.
        self.conn.execute("""CREATE TABLE IF NOT EXISTS users(
            id INTEGER PRIMARY KEY, username TEXT NOT NULL UNIQUE, password_hash TEXT NOT NULL,
            recovery_question_1 TEXT NOT NULL, recovery_answer_hash_1 TEXT NOT NULL,
            recovery_question_2 TEXT NOT NULL, recovery_answer_hash_2 TEXT NOT NULL,
            tour_completed INTEGER NOT NULL DEFAULT 0, created_at TEXT NOT NULL)""")
        def ensure_column(table, column, definition):
            # Re-read the schema immediately before altering it. If another
            # Streamlit run performs the same migration concurrently, verify
            # that the column now exists before treating the error as harmless.
            cols = {r[1] for r in self.conn.execute(f"PRAGMA table_info({table})")}
            if column in cols:
                return False
            try:
                self.conn.execute(f"ALTER TABLE {table} ADD COLUMN {column} {definition}")
                return True
            except Exception:
                refreshed = {r[1] for r in self.conn.execute(f"PRAGMA table_info({table})")}
                if column in refreshed:
                    return False
                raise

        user_cols = {r[1] for r in self.conn.execute("PRAGMA table_info(users)")}
        if ensure_column("users", "username", "TEXT") and "email" in user_cols:
            self.conn.execute("UPDATE users SET username=lower(substr(email,1,instr(email,'@')-1)) WHERE username IS NULL")
        for col, definition in {
            "recovery_question_1": "TEXT", "recovery_answer_hash_1": "TEXT",
            "recovery_question_2": "TEXT", "recovery_answer_hash_2": "TEXT",
            "tour_completed": "INTEGER NOT NULL DEFAULT 0"
        }.items():
            ensure_column("users", col, definition)
        self.conn.execute("CREATE UNIQUE INDEX IF NOT EXISTS idx_users_username ON users(username)")
        self.conn.execute("""CREATE TABLE IF NOT EXISTS auth_sessions(
            id INTEGER PRIMARY KEY, user_id INTEGER NOT NULL, token_hash TEXT NOT NULL UNIQUE,
            expires_at TEXT NOT NULL, created_at TEXT NOT NULL)""")
        self.conn.execute("""CREATE TABLE IF NOT EXISTS recovery_attempts(
            username TEXT PRIMARY KEY, attempts INTEGER NOT NULL DEFAULT 0, locked_until TEXT)""")
        self.conn.commit()
        existing = {r[0] for r in self.conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        definitions = {
            "subjects": "user_id INTEGER",
            "sources": "user_id INTEGER",
            "ingestion_jobs": "user_id INTEGER",
            "lessons": "user_id INTEGER",
            "questions": "user_id INTEGER",
            "question_attempts": "user_id INTEGER",
            "review_cards": "user_id INTEGER",
            "study_sessions": "user_id INTEGER",
        }
        # Create original tables first when starting from an empty database.
        for statement in ["CREATE TABLE IF NOT EXISTS subjects(id INTEGER PRIMARY KEY, user_id INTEGER, name TEXT NOT NULL, description TEXT DEFAULT '', UNIQUE(user_id,name))","CREATE TABLE IF NOT EXISTS sources(id INTEGER PRIMARY KEY, subject_id INTEGER NOT NULL, kind TEXT, title TEXT, source_ref TEXT, content TEXT, content_hash TEXT, created_at TEXT)","CREATE TABLE IF NOT EXISTS ingestion_jobs(id INTEGER PRIMARY KEY, source_id INTEGER, status TEXT, error TEXT, created_at TEXT)","CREATE TABLE IF NOT EXISTS lessons(id INTEGER PRIMARY KEY, source_id INTEGER NOT NULL, title TEXT, body TEXT, source_ref TEXT, created_at TEXT)","CREATE TABLE IF NOT EXISTS questions(id INTEGER PRIMARY KEY, lesson_id INTEGER NOT NULL, kind TEXT, prompt TEXT, answer TEXT, choices TEXT, explanation TEXT)","CREATE TABLE IF NOT EXISTS question_attempts(id INTEGER PRIMARY KEY, question_id INTEGER, answer TEXT, correct INTEGER, xp INTEGER, created_at TEXT)","CREATE TABLE IF NOT EXISTS review_cards(id INTEGER PRIMARY KEY, lesson_id INTEGER UNIQUE, due_at TEXT, interval_days INTEGER DEFAULT 1, repetitions INTEGER DEFAULT 0, lapses INTEGER DEFAULT 0)","CREATE TABLE IF NOT EXISTS study_sessions(id INTEGER PRIMARY KEY, questions INTEGER, xp INTEGER, created_at TEXT)"]:
            self.conn.execute(statement)
        for table, column in definitions.items():
            name, definition = column.split(" ", 1)
            ensure_column(table, name, definition)
        # Replace the old global UNIQUE(name) constraint with account-scoped uniqueness.
        self.conn.commit()
        global_unique = False
        for index in self.conn.execute("PRAGMA index_list(subjects)"):
            if index[2]:
                indexed = [col[2] for col in self.conn.execute("PRAGMA index_info(" + index[1] + ")")]
                if indexed == ["name"]:
                    global_unique = True
                    break
        if global_unique:
            self.conn.execute("PRAGMA foreign_keys=OFF")
            self.conn.execute("""CREATE TABLE subjects_new(
                id INTEGER PRIMARY KEY, user_id INTEGER, name TEXT NOT NULL,
                description TEXT DEFAULT '', UNIQUE(user_id,name))""")
            self.conn.execute("INSERT INTO subjects_new(id,user_id,name,description) SELECT id,user_id,name,description FROM subjects")
            self.conn.execute("DROP TABLE subjects")
            self.conn.execute("ALTER TABLE subjects_new RENAME TO subjects")
            self.conn.execute("PRAGMA foreign_keys=ON")
        self.conn.execute("CREATE UNIQUE INDEX IF NOT EXISTS idx_subjects_user_name ON subjects(user_id,name)")
        # Existing single-user content is claimed by the first account registered.
        self.conn.commit()

    def create_user(self, username, password_hash, question1, answer_hash1, question2, answer_hash2):
        if self.conn.execute("SELECT 1 FROM users WHERE username=? COLLATE NOCASE", (username,)).fetchone():
            raise ValueError("That username is already taken. Please choose another.")
        now = datetime.now(timezone.utc).isoformat()
        cols = {r[1] for r in self.conn.execute("PRAGMA table_info(users)")}
        legacy_name = "name" in cols
        legacy_email = "email" in cols
        if legacy_name and legacy_email:
            cur = self.conn.execute("""INSERT INTO users(username,name,email,password_hash,recovery_question_1,recovery_answer_hash_1,recovery_question_2,recovery_answer_hash_2,created_at)
                VALUES(?,?,?,?,?,?,?,?,?)""",
                (username, username, username.lower()+"@local.invalid", password_hash, question1, answer_hash1, question2, answer_hash2, now))
        elif legacy_name:
            cur = self.conn.execute("""INSERT INTO users(username,name,password_hash,recovery_question_1,recovery_answer_hash_1,recovery_question_2,recovery_answer_hash_2,created_at)
                VALUES(?,?,?,?,?,?,?,?)""",
                (username, username, password_hash, question1, answer_hash1, question2, answer_hash2, now))
        elif legacy_email:
            cur = self.conn.execute("""INSERT INTO users(username,email,password_hash,recovery_question_1,recovery_answer_hash_1,recovery_question_2,recovery_answer_hash_2,created_at)
                VALUES(?,?,?,?,?,?,?,?)""",
                (username, username.lower()+"@local.invalid", password_hash, question1, answer_hash1, question2, answer_hash2, now))
        else:
            cur = self.conn.execute("""INSERT INTO users(username,password_hash,recovery_question_1,recovery_answer_hash_1,recovery_question_2,recovery_answer_hash_2,created_at)
                VALUES(?,?,?,?,?,?,?)""",
                (username, password_hash, question1, answer_hash1, question2, answer_hash2, now))
        user_id = cur.lastrowid
        if self.conn.execute("SELECT COUNT(*) FROM users").fetchone()[0] == 1:
            for table in ("subjects","sources","ingestion_jobs","lessons","questions","question_attempts","review_cards","study_sessions"):
                self.conn.execute(f"UPDATE {table} SET user_id=? WHERE user_id IS NULL", (user_id,))
        self.conn.commit()
        return user_id

    def get_user_by_username(self, username):
        row = self.conn.execute("SELECT * FROM users WHERE username=? COLLATE NOCASE", (username,)).fetchone()
        return dict(row) if row else None

    def recovery_data(self, username):
        row = self.conn.execute("""SELECT id,username,recovery_question_1,recovery_answer_hash_1,
            recovery_question_2,recovery_answer_hash_2 FROM users WHERE username=? COLLATE NOCASE""",(username,)).fetchone()
        return dict(row) if row else None

    def recovery_data_by_id(self, user_id):
        row = self.conn.execute("""SELECT id,username,recovery_question_1,recovery_answer_hash_1,
            recovery_question_2,recovery_answer_hash_2 FROM users WHERE id=?""",(user_id,)).fetchone()
        return dict(row) if row else None

    def recovery_locked(self, username):
        row=self.conn.execute("SELECT locked_until FROM recovery_attempts WHERE username=? COLLATE NOCASE",(username,)).fetchone()
        return bool(row and row[0] and row[0] > datetime.now(timezone.utc).isoformat())

    def record_recovery_failure(self, username):
        from datetime import timedelta
        now=datetime.now(timezone.utc)
        row=self.conn.execute("SELECT attempts FROM recovery_attempts WHERE username=? COLLATE NOCASE",(username,)).fetchone()
        attempts=(row[0] if row else 0)+1
        locked=(now+timedelta(minutes=15)).isoformat() if attempts>=5 else None
        self.conn.execute("""INSERT INTO recovery_attempts(username,attempts,locked_until) VALUES(?,?,?)
            ON CONFLICT(username) DO UPDATE SET attempts=excluded.attempts,locked_until=excluded.locked_until""",(username,attempts,locked))
        self.conn.commit()

    def clear_recovery_failures(self, username):
        self.conn.execute("DELETE FROM recovery_attempts WHERE username=? COLLATE NOCASE",(username,))
        self.conn.commit()

    def reset_user_password(self, user_id, password_hash):
        self.conn.execute("UPDATE users SET password_hash=? WHERE id=?", (password_hash,user_id))
        self.conn.execute("DELETE FROM auth_sessions WHERE user_id=?", (user_id,))
        self.conn.commit()

    def tour_completed(self, user_id):
        row=self.conn.execute("SELECT tour_completed FROM users WHERE id=?",(user_id,)).fetchone()
        return bool(row and row[0])

    def complete_tour(self, user_id):
        self.conn.execute("UPDATE users SET tour_completed=1 WHERE id=?",(user_id,))
        self.conn.commit()

    def create_auth_session(self, user_id, token_hash, expires_at):
        self.conn.execute("INSERT INTO auth_sessions(user_id,token_hash,expires_at,created_at) VALUES(?,?,?,?)",
                          (user_id,token_hash,expires_at,datetime.now(timezone.utc).isoformat()))
        self.conn.commit()

    def user_for_session(self, token_hash):
        now = datetime.now(timezone.utc).isoformat()
        row = self.conn.execute("""SELECT u.id,u.username FROM users u
            JOIN auth_sessions s ON s.user_id=u.id
            WHERE s.token_hash=? AND s.expires_at>?""", (token_hash,now)).fetchone()
        return dict(row) if row else None

    def revoke_auth_session(self, token_hash):
        self.conn.execute("DELETE FROM auth_sessions WHERE token_hash=?", (token_hash,))
        self.conn.commit()

    def _require_user(self):
        if self.user_id is None:
            raise RuntimeError("Set Database(user_id=...) before accessing personal learning data.")

    def onboarding_snapshot(self):
        """Return the user's learning stage using their actual saved activity."""
        self._require_user()
        row = self.conn.execute("""
            SELECT
                (SELECT COUNT(*) FROM subjects WHERE user_id=?) AS folders,
                (SELECT COUNT(*) FROM sources WHERE user_id=?) AS sources,
                (SELECT COUNT(*) FROM lessons WHERE user_id=?) AS lessons,
                (SELECT COUNT(*) FROM question_attempts WHERE user_id=?) AS attempts
        """, (self.user_id, self.user_id, self.user_id, self.user_id)).fetchone()
        return {"folders": row[0], "sources": row[1], "lessons": row[2], "attempts": row[3]}

    def subjects(self):
        self._require_user()
        return [dict(r) for r in self.conn.execute("SELECT * FROM subjects WHERE user_id=? ORDER BY name",(self.user_id,))]

    def add_subject(self, name, description=""):
        self._require_user()
        self.conn.execute("INSERT OR IGNORE INTO subjects(user_id,name,description) VALUES(?,?,?)", (self.user_id,name,description))
        self.conn.commit()

    def ensure_subject(self, name):
        self.add_subject(name)
        return self.conn.execute("SELECT id FROM subjects WHERE user_id=? AND name=?",(self.user_id,name)).fetchone()[0]

    def source_exists(self, subject_id, kind, source_ref):
        """Check whether this exact source URL is already saved in this folder."""
        self._require_user()
        return bool(self.conn.execute(
            "SELECT 1 FROM sources WHERE user_id=? AND subject_id=? AND kind=? AND source_ref=? LIMIT 1",
            (self.user_id, subject_id, kind, source_ref)
        ).fetchone())

    def add_source(self, sid, kind, title, ref, content):
        self._require_user()
        if not self.conn.execute("SELECT 1 FROM subjects WHERE id=? AND user_id=?", (sid,self.user_id)).fetchone():
            raise ValueError("That folder does not belong to this account.")
        digest = hashlib.sha256(content.encode()).hexdigest()
        row = self.conn.execute("SELECT id FROM sources WHERE user_id=? AND subject_id=? AND content_hash=?", (self.user_id,sid,digest)).fetchone()
        if row: return row[0]
        now=datetime.now(timezone.utc).isoformat()
        cur = self.conn.execute("INSERT INTO sources(user_id,subject_id,kind,title,source_ref,content,content_hash,created_at) VALUES(?,?,?,?,?,?,?,?)",
                                (self.user_id,sid,kind,title,ref,content,digest,now))
        source_id=cur.lastrowid
        self.conn.execute("INSERT INTO ingestion_jobs(user_id,source_id,status,created_at) VALUES(?,?,?,?)",(self.user_id,source_id,"completed",now))
        self.conn.commit()
        return source_id

    def save_lessons(self, source_id, lessons):
        self._require_user()
        if not self.conn.execute("SELECT 1 FROM sources WHERE id=? AND user_id=?", (source_id,self.user_id)).fetchone():
            raise ValueError("That source does not belong to this account.")
        for item in lessons:
            cur=self.conn.execute("INSERT INTO lessons(user_id,source_id,title,body,source_ref,created_at) VALUES(?,?,?,?,?,?)",
                                  (self.user_id,source_id,item["title"],item["body"],item.get("source_ref","Source"),datetime.now(timezone.utc).isoformat()))
            lid=cur.lastrowid
            self.conn.execute("INSERT OR IGNORE INTO review_cards(user_id,lesson_id,due_at) VALUES(?,?,?)",
                              (self.user_id,lid,datetime.now(timezone.utc).isoformat()))
            for q in item.get("questions",[]):
                self.conn.execute("INSERT INTO questions(user_id,lesson_id,kind,prompt,answer,choices,explanation) VALUES(?,?,?,?,?,?,?)",
                                  (self.user_id,lid,q.get("kind","short"),q["prompt"],q["answer"],"\n".join(q.get("choices",[])),q.get("explanation","")))
        self.conn.commit()

    def lessons(self, focus="All subjects"):
        self._require_user()
        sql="SELECT l.*,s.name subject FROM lessons l JOIN sources x ON x.id=l.source_id JOIN subjects s ON s.id=x.subject_id WHERE l.user_id=?"
        args=[self.user_id]
        if focus!="All subjects": sql+=" AND s.name=?"; args.append(focus)
        return [dict(r) for r in self.conn.execute(sql+" ORDER BY l.id DESC",args)]

    def question_count(self,lid):
        self._require_user()
        return self.conn.execute("SELECT COUNT(*) FROM questions WHERE user_id=? AND lesson_id=?",(self.user_id,lid)).fetchone()[0]

    def _question_rows(self, where="1=1", args=()):
        self._require_user()
        rows=self.conn.execute(f"""SELECT q.*,l.title lesson_title,r.id review_id
            FROM questions q JOIN lessons l ON l.id=q.lesson_id
            JOIN sources x ON x.id=l.source_id JOIN subjects s ON s.id=x.subject_id
            LEFT JOIN review_cards r ON r.lesson_id=l.id AND r.user_id=q.user_id
            WHERE q.user_id=? AND {where}""",(self.user_id,*args)).fetchall()
        out=[]
        for row in rows:
            d=dict(row); d["choices"]=[x for x in (d["choices"] or "").split("\n") if x]; out.append(d)
        return out

    def due_reviews(self):
        self._require_user()
        return self.conn.execute("SELECT id,lesson_id FROM review_cards WHERE user_id=? AND due_at<=?",(self.user_id,datetime.now(timezone.utc).isoformat())).fetchall()

    def weak_lessons(self, focus="All subjects"):
        self._require_user()
        sql="SELECT lesson_id FROM review_cards WHERE user_id=? AND lapses>0"
        args=[self.user_id]
        if focus!="All subjects": sql+=" AND lesson_id IN (SELECT l.id FROM lessons l JOIN sources x ON x.id=l.source_id JOIN subjects s ON s.id=x.subject_id WHERE s.name=? AND l.user_id=?)"; args.extend([focus,self.user_id])
        return self.conn.execute(sql+" ORDER BY lapses DESC LIMIT 30",args).fetchall()

    def new_lessons(self, focus="All subjects"):
        self._require_user()
        sql="""SELECT l.id FROM lessons l WHERE l.user_id=? AND NOT EXISTS
            (SELECT 1 FROM questions q JOIN question_attempts a ON a.question_id=q.id WHERE q.lesson_id=l.id AND a.user_id=l.user_id)"""
        args=[self.user_id]
        if focus!="All subjects": sql+=" AND l.id IN (SELECT l2.id FROM lessons l2 JOIN sources x ON x.id=l2.source_id JOIN subjects s ON s.id=x.subject_id WHERE s.name=? AND l2.user_id=?)"; args.extend([focus,self.user_id])
        return self.conn.execute(sql+" ORDER BY l.id DESC LIMIT 50",args).fetchall()

    def questions_for_lesson(self,lid): return self._question_rows("l.id=?",(lid,))
    def due_questions(self, focus="All subjects"):
        where="r.due_at<=?"
        args=[datetime.now(timezone.utc).isoformat()]
        if focus!="All subjects": where+=" AND s.name=?"; args.append(focus)
        return self._question_rows(where,args)

    def weak_questions(self, focus="All subjects"):
        where="r.lapses>0"
        args=[]
        if focus!="All subjects": where+=" AND s.name=?"; args.append(focus)
        return self._question_rows(where+" ORDER BY r.lapses DESC LIMIT 50",args)

    def new_questions(self,focus="All subjects"):
        where="q.id NOT IN (SELECT question_id FROM question_attempts WHERE user_id=?)"
        args=[self.user_id]
        if focus!="All subjects": where+=" AND s.name=?"; args.append(focus)
        return self._question_rows(where+" ORDER BY q.id DESC LIMIT 100",args)

    def record_attempt(self,q,answer,correct,xp):
        self._require_user()
        if not self.conn.execute("SELECT 1 FROM questions WHERE id=? AND user_id=?", (q["id"],self.user_id)).fetchone():
            raise ValueError("That question does not belong to this account.")
        self.conn.execute("INSERT INTO question_attempts(user_id,question_id,answer,correct,xp,created_at) VALUES(?,?,?,?,?,?)",
                          (self.user_id,q["id"],answer,int(correct),xp,datetime.now(timezone.utc).isoformat()))
        self.conn.commit()

    def update_review(self,rid,due,interval,reps,lapses):
        self._require_user()
        self.conn.execute("UPDATE review_cards SET due_at=?,interval_days=?,repetitions=?,lapses=? WHERE id=? AND user_id=?",
                          (due,interval,reps,lapses,rid,self.user_id)); self.conn.commit()

    def log_session(self,n,xp):
        self._require_user()
        self.conn.execute("INSERT INTO study_sessions(user_id,questions,xp,created_at) VALUES(?,?,?,?)",
                          (self.user_id,n,xp,datetime.now(timezone.utc).isoformat())); self.conn.commit()

    def stats(self):
        self._require_user()
        return {"xp":self.conn.execute("SELECT COALESCE(SUM(xp),0) FROM question_attempts WHERE user_id=?",(self.user_id,)).fetchone()[0],
                "attempts":self.conn.execute("SELECT COUNT(*) FROM question_attempts WHERE user_id=?",(self.user_id,)).fetchone()[0],
                "lessons":self.conn.execute("SELECT COUNT(*) FROM lessons WHERE user_id=?",(self.user_id,)).fetchone()[0]}

    def recent_activity(self):
        self._require_user()
        return [dict(r) for r in self.conn.execute("SELECT questions,xp,created_at FROM study_sessions WHERE user_id=? ORDER BY id DESC LIMIT 20",(self.user_id,))]
