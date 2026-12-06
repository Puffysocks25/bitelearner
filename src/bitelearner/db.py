import sqlite3
from pathlib import Path
from datetime import datetime, timezone

SCHEMA = """
CREATE TABLE IF NOT EXISTS subjects(id INTEGER PRIMARY KEY, name TEXT UNIQUE NOT NULL, description TEXT DEFAULT '');
CREATE TABLE IF NOT EXISTS sources(id INTEGER PRIMARY KEY, subject_id INTEGER NOT NULL, kind TEXT, title TEXT, source_ref TEXT, content TEXT, content_hash TEXT, created_at TEXT, FOREIGN KEY(subject_id) REFERENCES subjects(id));
CREATE TABLE IF NOT EXISTS ingestion_jobs(id INTEGER PRIMARY KEY, source_id INTEGER, status TEXT, error TEXT, created_at TEXT);
CREATE TABLE IF NOT EXISTS lessons(id INTEGER PRIMARY KEY, source_id INTEGER NOT NULL, title TEXT, body TEXT, source_ref TEXT, created_at TEXT, FOREIGN KEY(source_id) REFERENCES sources(id));
CREATE TABLE IF NOT EXISTS questions(id INTEGER PRIMARY KEY, lesson_id INTEGER NOT NULL, kind TEXT, prompt TEXT, answer TEXT, choices TEXT, explanation TEXT, FOREIGN KEY(lesson_id) REFERENCES lessons(id));
CREATE TABLE IF NOT EXISTS question_attempts(id INTEGER PRIMARY KEY, question_id INTEGER, answer TEXT, correct INTEGER, xp INTEGER, created_at TEXT);
CREATE TABLE IF NOT EXISTS review_cards(id INTEGER PRIMARY KEY, lesson_id INTEGER UNIQUE, due_at TEXT, interval_days INTEGER DEFAULT 1, repetitions INTEGER DEFAULT 0, lapses INTEGER DEFAULT 0, FOREIGN KEY(lesson_id) REFERENCES lessons(id));
CREATE TABLE IF NOT EXISTS study_sessions(id INTEGER PRIMARY KEY, questions INTEGER, xp INTEGER, created_at TEXT);
"""

class Database:
    def __init__(self, path=None):
        self.path = path or "bitelearner.db"
        self.remote = False
        self.conn = None
        try:
            from .config import settings
            cfg = settings()
            if cfg.get("TURSO_DATABASE_URL") and cfg.get("TURSO_AUTH_TOKEN"):
                import libsql
                self.conn = libsql.connect("bitelearner-local.db", sync_url=cfg["TURSO_DATABASE_URL"], auth_token=cfg["TURSO_AUTH_TOKEN"])
                self.remote = True
        except Exception:
            self.conn = None
        if self.conn is None:
            self.conn = sqlite3.connect(self.path, check_same_thread=False)
        self.conn.row_factory = sqlite3.Row
        self.conn.execute("PRAGMA foreign_keys=ON")

    def initialize(self):
        self.conn.executescript(SCHEMA)
        self.conn.commit()

    def subjects(self):
        return [dict(r) for r in self.conn.execute("SELECT * FROM subjects ORDER BY name")]

    def add_subject(self, name, description=""):
        self.conn.execute("INSERT OR IGNORE INTO subjects(name,description) VALUES(?,?)", (name, description)); self.conn.commit()

    def ensure_subject(self, name):
        self.add_subject(name)
        return self.conn.execute("SELECT id FROM subjects WHERE name=?", (name,)).fetchone()[0]

    def add_source(self, sid, kind, title, ref, content):
        import hashlib
        digest = hashlib.sha256(content.encode()).hexdigest()
        row = self.conn.execute("SELECT id FROM sources WHERE subject_id=? AND content_hash=?", (sid, digest)).fetchone()
        if row: return row[0]
        cur = self.conn.execute("INSERT INTO sources(subject_id,kind,title,source_ref,content,content_hash,created_at) VALUES(?,?,?,?,?,?,?)", (sid,kind,title,ref,content,digest,datetime.now(timezone.utc).isoformat()))
        source_id = cur.lastrowid
        self.conn.execute("INSERT INTO ingestion_jobs(source_id,status,created_at) VALUES(?,?,?)", (source_id,"completed",datetime.now(timezone.utc).isoformat()))
        self.conn.commit(); return source_id

    def save_lessons(self, source_id, lessons):
        for item in lessons:
            cur = self.conn.execute("INSERT INTO lessons(source_id,title,body,source_ref,created_at) VALUES(?,?,?,?,?)", (source_id,item["title"],item["body"],item.get("source_ref","Source"),datetime.now(timezone.utc).isoformat()))
            lid = cur.lastrowid
            self.conn.execute("INSERT OR IGNORE INTO review_cards(lesson_id,due_at) VALUES(?,?)", (lid,datetime.now(timezone.utc).isoformat()))
            for q in item.get("questions", []):
                choices = "\n".join(q.get("choices", []))
                self.conn.execute("INSERT INTO questions(lesson_id,kind,prompt,answer,choices,explanation) VALUES(?,?,?,?,?,?)", (lid,q.get("kind","short"),q["prompt"],q["answer"],choices,q.get("explanation","")))
        self.conn.commit()

    def lessons(self, focus="All subjects"):
        sql = "SELECT l.*,s.name subject FROM lessons l JOIN sources x ON x.id=l.source_id JOIN subjects s ON s.id=x.subject_id"
        args=()
        if focus != "All subjects": sql += " WHERE s.name=?"; args=(focus,)
        return [dict(r) for r in self.conn.execute(sql+" ORDER BY l.id DESC",args)]

    def question_count(self, lid): return self.conn.execute("SELECT COUNT(*) FROM questions WHERE lesson_id=?",(lid,)).fetchone()[0]

    def _question_rows(self, where="1=1", args=()):
        rows=self.conn.execute(f"SELECT q.*,l.title lesson_title,r.id review_id FROM questions q JOIN lessons l ON l.id=q.lesson_id LEFT JOIN review_cards r ON r.lesson_id=l.id WHERE {where}",args).fetchall()
        out=[]
        for r in rows:
            d=dict(r); d["choices"]=[x for x in d["choices"].split("\n") if x]; out.append(d)
        return out

    def due_reviews(self): return self.conn.execute("SELECT id,lesson_id FROM review_cards WHERE due_at<=?",(datetime.now(timezone.utc).isoformat(),)).fetchall()
    def weak_lessons(self, focus="All subjects"):
        return self.conn.execute("SELECT lesson_id FROM review_cards WHERE lapses>0 ORDER BY lapses DESC LIMIT 30").fetchall()
    def new_lessons(self, focus="All subjects"):
        return self.conn.execute("SELECT l.id FROM lessons l LEFT JOIN question_attempts a ON a.question_id IN (SELECT id FROM questions WHERE lesson_id=l.id) WHERE a.id IS NULL ORDER BY l.id DESC LIMIT 50").fetchall()
    def questions_for_lesson(self, lid): return self._question_rows("l.id=?",(lid,))
    def due_questions(self): return self._question_rows("r.due_at<=?",(datetime.now(timezone.utc).isoformat(),))
    def weak_questions(self): return self._question_rows("r.lapses>0 ORDER BY r.lapses DESC LIMIT 50")
    def new_questions(self, focus="All subjects"):
        return self._question_rows("q.id NOT IN (SELECT question_id FROM question_attempts) ORDER BY q.id DESC LIMIT 100")
    def record_attempt(self,q,answer,correct,xp):
        self.conn.execute("INSERT INTO question_attempts(question_id,answer,correct,xp,created_at) VALUES(?,?,?,?,?)",(q["id"],answer,int(correct),xp,datetime.now(timezone.utc).isoformat())); self.conn.commit()
    def update_review(self,rid,due,interval,reps,lapses):
        self.conn.execute("UPDATE review_cards SET due_at=?,interval_days=?,repetitions=?,lapses=? WHERE id=?",(due,interval,reps,lapses,rid)); self.conn.commit()
    def log_session(self,n,xp):
        self.conn.execute("INSERT INTO study_sessions(questions,xp,created_at) VALUES(?,?,?)",(n,xp,datetime.now(timezone.utc).isoformat())); self.conn.commit()
    def stats(self):
        return {"xp":self.conn.execute("SELECT COALESCE(SUM(xp),0) FROM question_attempts").fetchone()[0],"attempts":self.conn.execute("SELECT COUNT(*) FROM question_attempts").fetchone()[0],"lessons":self.conn.execute("SELECT COUNT(*) FROM lessons").fetchone()[0]}
    def recent_activity(self): return [dict(r) for r in self.conn.execute("SELECT questions,xp,created_at FROM study_sessions ORDER BY id DESC LIMIT 20")]
