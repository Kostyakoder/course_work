import sqlite3
import time


class SQLiteDB:
    def __init__(self, db_path="app.db"):
        self.db_path = str(db_path)
        self._init_db()

    def _get_conn(self):
        conn = sqlite3.connect(self.db_path, timeout=30)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys = ON")
        return conn

    def _init_db(self):
        with self._get_conn() as conn:
            conn.executescript("""
                CREATE TABLE IF NOT EXISTS Client (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    datetime INTEGER, ip TEXT, locale TEXT, platform TEXT
                );
                CREATE TABLE IF NOT EXISTS Task (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    datetime INTEGER, payload TEXT, client INTEGER, tags TEXT,
                    state TEXT NOT NULL DEFAULT 'idle',
                    FOREIGN KEY(client) REFERENCES Client(id) ON DELETE CASCADE
                );
                CREATE TABLE IF NOT EXISTS Response (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    datetime INTEGER, output TEXT, state TEXT, failure TEXT,
                    task INTEGER, cache_hit INTEGER, duration INTEGER,
                    FOREIGN KEY(task) REFERENCES Task(id) ON DELETE CASCADE
                );
            """)
            conn.execute("UPDATE Task SET state='idle' WHERE state='new'")

    @staticmethod
    def _as_dict(row):
        return dict(row) if row is not None else None

    def create_client(self, ip, locale, platform):
        created = int(time.time())
        with self._get_conn() as conn:
            cur = conn.execute(
                "INSERT INTO Client(datetime, ip, locale, platform) "
                "VALUES (?, ?, ?, ?)",
                (created, ip, locale, platform),
            )
            return {
                "id": cur.lastrowid,
                "datetime": created,
                "ip": ip,
                "locale": locale,
                "platform": platform,
            }

    def delete_client(self, client_id):
        with self._get_conn() as conn:
            cur = conn.execute("DELETE FROM Client WHERE id=?", (client_id,))
            return client_id if cur.rowcount else "Client not found"

    def get_all_clients(self):
        with self._get_conn() as conn:
            return [dict(row) for row in conn.execute("SELECT * FROM Client")]

    def get_client_by_id(self, client_id):
        with self._get_conn() as conn:
            row = conn.execute(
                "SELECT * FROM Client WHERE id=?", (client_id,)
            ).fetchone()
            return self._as_dict(row) or "Client not found"

    def create_task(self, payload, client, tags, state="idle"):
        created = int(time.time())
        with self._get_conn() as conn:
            cur = conn.execute(
                "INSERT INTO Task(datetime, payload, client, tags, state) "
                "VALUES (?, ?, ?, ?, 'idle')",
                (created, payload, client, tags),
            )
            return {
                "id": cur.lastrowid,
                "datetime": created,
                "payload": payload,
                "client": client,
                "tags": tags,
                "state": "idle",
            }

    def delete_task(self, task_id):
        with self._get_conn() as conn:
            cur = conn.execute("DELETE FROM Task WHERE id=?", (task_id,))
            return task_id if cur.rowcount else "Task not found"

    def get_all_tasks(self):
        with self._get_conn() as conn:
            return [dict(row) for row in
                    conn.execute("SELECT * FROM Task ORDER BY id")]

    def get_task_by_id(self, task_id):
        with self._get_conn() as conn:
            row = conn.execute("SELECT * FROM Task WHERE id=?",
                               (task_id,)).fetchone()
            return self._as_dict(row) or "Task not found"

    def claim_next_task(self):
        with self._get_conn() as conn:
            conn.execute("BEGIN IMMEDIATE")
            row = conn.execute(
                "SELECT * FROM Task WHERE state IN ('idle', 'working') "
                "ORDER BY id LIMIT 1"
            ).fetchone()
            if row is None:
                conn.commit()
                return None
            conn.execute("UPDATE Task SET state='working' WHERE id=?",
                         (row["id"],))
            claimed = conn.execute(
                "SELECT * FROM Task WHERE id=?", (row["id"],)
            ).fetchone()
            conn.commit()
            return dict(claimed)

    def update_task_state(self, task_id, state):
        with self._get_conn() as conn:
            cur = conn.execute("UPDATE Task SET state=? WHERE id=?",
                               (state, task_id))
            return cur.rowcount > 0

    def create_response(self, output, state,
                        failure, task, cache_hit=0, duration=0):
        created = int(time.time())
        with self._get_conn() as conn:
            cur = conn.execute(
                """INSERT INTO Response(datetime, output, state, failure, task,
                   cache_hit, duration) VALUES (?, ?, ?, ?, ?, ?, ?)""",
                (created, output, state, failure, task, cache_hit, duration),
            )
            return {
                "id": cur.lastrowid,
                "datetime": created,
                "output": output,
                "state": state,
                "failure": failure,
                "task": task,
                "cache_hit": cache_hit,
                "duration": duration,
            }

    def get_all_responses(self):
        with self._get_conn() as conn:
            return [
                dict(row) for row in
                conn.execute("SELECT * FROM Response ORDER BY id")
            ]

    def get_response_by_id(self, response_id):
        with self._get_conn() as conn:
            row = conn.execute(
                "SELECT * FROM Response WHERE id=?", (response_id,)
            ).fetchone()
            return self._as_dict(row) or "Response not found"

    def get_responses_by_task(self, task_id):
        with self._get_conn() as conn:
            return [
                dict(row)
                for row in conn.execute(
                    "SELECT * FROM Response WHERE task=? ORDER BY id",
                    (task_id,)
                )
            ]

    def query_report(self):
        cutoff = int(time.time()) - 8 * 60
        with self._get_conn() as conn:
            return [
                dict(row)
                for row in conn.execute(
                    """SELECT c.platform, t.tags
                    FROM Client c JOIN Task t ON c.id=t.client
                   WHERE t.datetime>?""",
                    (cutoff,),
                )
            ]
