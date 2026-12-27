"""The queue: every invoice the service has received, and what became of it.

One SQLite file on a persistent volume. An invoice is written here before anything else
happens, so a crash or an outage never loses it.

    queued      received, waiting for the worker
    processing  the worker has it right now
    waiting     the model or the ERP was unavailable; it will be tried again at next_attempt_at
    posted      a vendor bill was posted in the ERP
    held        a draft bill (or a note on an existing bill) is waiting for a person in the ERP
    failed      the ERP rejected it in a way retrying cannot fix; a person must look

SQLite means one copy of the service at a time. Running several copies needs this table in
Postgres with row locking; that is noted in the README, not built.
"""
import json
import sqlite3
import threading
import time
import uuid
from pathlib import Path

FINAL = ("posted", "held", "failed")
SCHEMA = """
create table if not exists invoices (
    id text primary key,
    filename text not null,
    sha256 text not null,
    received_at real not null,
    status text not null,
    attempts integer not null default 0,
    next_attempt_at real not null default 0,
    lease_until real not null default 0,
    last_error text,
    decision text,
    reasons text,
    bill_id integer,
    bill_name text,
    finished_at real,
    result text,
    strikes integer not null default 0
);
create index if not exists invoices_status on invoices(status, next_attempt_at);
"""


class Store:
    def __init__(self, data_dir: str | Path):
        self.dir = Path(data_dir)
        (self.dir / "inbox").mkdir(parents=True, exist_ok=True)
        self._lock = threading.Lock()
        self._db = sqlite3.connect(self.dir / "queue.sqlite3", check_same_thread=False, isolation_level=None)
        self._db.row_factory = sqlite3.Row
        self._db.execute("pragma journal_mode=wal")
        self._db.executescript(SCHEMA)
        if "strikes" not in {r["name"] for r in self._db.execute("pragma table_info(invoices)")}:
            self._db.execute("alter table invoices add column strikes integer not null default 0")   # older queue file

    def pdf_path(self, item_id: str) -> Path:
        return self.dir / "inbox" / f"{item_id}.pdf"

    def add(self, filename: str, content: bytes, sha256: str) -> dict:
        item_id = uuid.uuid4().hex[:20]
        self.pdf_path(item_id).write_bytes(content)         # the file first, then the row
        with self._lock:
            self._db.execute("insert into invoices (id, filename, sha256, received_at, status) values (?,?,?,?,?)",
                             (item_id, filename, sha256, time.time(), "queued"))
        return self.get(item_id)

    def add_typed(self, item_id: str, label: str, result: dict) -> dict:
        """An invoice entered as fields, without a PDF. It is final from the start: always held."""
        with self._lock:
            self._db.execute("insert into invoices (id, filename, sha256, received_at, status) values (?,?,?,?,?)",
                             (item_id, label, "", time.time(), "processing"))
        self.finish(item_id, "held", result)
        return self.get(item_id)

    def get(self, item_id: str) -> dict | None:
        row = self._db.execute("select * from invoices where id=?", (item_id,)).fetchone()
        return self._row(row)

    def list(self, status: str | None = None, limit: int = 500) -> list[dict]:
        q, args = "select * from invoices", ()
        if status:
            q, args = q + " where status=?", (status,)
        return [self._row(r) for r in self._db.execute(q + " order by received_at limit ?", (*args, limit))]

    def claim(self, lease_seconds: float = 300) -> dict | None:
        """Take the oldest unfinished invoice, if it is due.

        Strictly in arrival order: if the oldest one is waiting for a retry, nothing behind it is
        started. An outage hits every invoice alike, so nothing is lost by waiting, and arrival
        order is what makes "the second copy of an invoice is the duplicate" true.
        A lease marks the invoice as ours; if this process dies the lease runs out."""
        now = time.time()
        with self._lock:
            row = self._db.execute(
                "select * from invoices where status in ('queued','waiting','processing') "
                "order by received_at, rowid limit 1").fetchone()
            if row is None:
                return None
            due = row["lease_until"] <= now if row["status"] == "processing" else row["next_attempt_at"] <= now
            if not due:
                return None
            self._db.execute("update invoices set status='processing', attempts=attempts+1, lease_until=? where id=?",
                             (now + lease_seconds, row["id"]))
        return self.get(row["id"])

    def release_interrupted(self) -> int:
        """At start-up: anything still marked "processing" was cut off when the last process died.
        There is only ever one copy of the service, so it is safe to take those back at once."""
        with self._lock:
            cur = self._db.execute("update invoices set status='queued', lease_until=0 where status='processing'")
        return cur.rowcount

    def finish(self, item_id: str, status: str, result: dict) -> None:
        assert status in FINAL
        with self._lock:
            self._db.execute(
                "update invoices set status=?, decision=?, reasons=?, bill_id=?, bill_name=?, finished_at=?, "
                "last_error=?, result=? where id=?",
                (status, result.get("decision"), json.dumps(result.get("reasons", [])), result.get("bill_id"),
                 result.get("bill_name"), time.time(), "; ".join(result.get("errors", [])) or None,
                 json.dumps(result, ensure_ascii=False), item_id))

    def retry_later(self, item_id: str, delay: float, error: str) -> None:
        with self._lock:
            self._db.execute("update invoices set status='waiting', next_attempt_at=?, last_error=? where id=?",
                             (time.time() + delay, error[:500], item_id))

    def strike(self, item_id: str) -> int:
        """Count one failure that happened while everything this invoice depends on was healthy."""
        with self._lock:
            self._db.execute("update invoices set strikes=strikes+1 where id=?", (item_id,))
        return self._db.execute("select strikes from invoices where id=?", (item_id,)).fetchone()["strikes"]

    def head(self) -> dict | None:
        """The oldest unfinished invoice, whatever its state."""
        return self._row(self._db.execute(
            "select * from invoices where status in ('queued','waiting','processing') "
            "order by received_at, rowid limit 1").fetchone())

    def make_due(self, item_id: str) -> None:
        with self._lock:
            self._db.execute("update invoices set next_attempt_at=0 where id=? and status='waiting'", (item_id,))

    def requeue(self, item_id: str) -> bool:
        """Put a failed invoice back in the queue (a person decided it is worth another go)."""
        with self._lock:
            cur = self._db.execute("update invoices set status='queued', strikes=0, next_attempt_at=0, "
                                   "last_error=null, finished_at=null where id=? and status='failed'", (item_id,))
        return cur.rowcount == 1

    def counts(self) -> dict[str, int]:
        out = {s: 0 for s in ("queued", "processing", "waiting", *FINAL)}
        for row in self._db.execute("select status, count(*) n from invoices group by status"):
            out[row["status"]] = row["n"]
        return out

    def oldest_unfinished_age(self) -> float:
        row = self._db.execute(
            "select min(received_at) t from invoices where status in ('queued','processing','waiting')").fetchone()
        return time.time() - row["t"] if row["t"] else 0.0

    @staticmethod
    def _row(row) -> dict | None:
        if row is None:
            return None
        d = dict(row)
        d["reasons"] = json.loads(d["reasons"]) if d["reasons"] else []
        d.pop("result", None)
        return d

    def result(self, item_id: str) -> dict | None:
        row = self._db.execute("select result from invoices where id=?", (item_id,)).fetchone()
        return json.loads(row["result"]) if row and row["result"] else None
