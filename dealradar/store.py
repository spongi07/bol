"""SQLite storage for deals, price history, the Pepper index and draft status."""

from __future__ import annotations

import json
import sqlite3
from datetime import datetime, timezone
from pathlib import Path
from typing import Iterable, Iterator

from dealradar.models import Deal, PepperThread

SCHEMA = """
CREATE TABLE IF NOT EXISTS deals (
    key TEXT PRIMARY KEY,
    source TEXT NOT NULL,
    data TEXT NOT NULL,
    first_seen TEXT NOT NULL,
    last_seen TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS price_history (
    key TEXT NOT NULL,
    price REAL NOT NULL,
    seen_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS price_history_key ON price_history(key);
CREATE TABLE IF NOT EXISTS pepper_threads (
    thread_id TEXT PRIMARY KEY,
    title TEXT NOT NULL,
    url TEXT NOT NULL,
    merchant TEXT,
    price REAL,
    published_at TEXT,
    expired INTEGER NOT NULL DEFAULT 0,
    link_host TEXT,
    origin TEXT,
    updated_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS draft_status (
    key TEXT PRIMARY KEY,
    status TEXT NOT NULL,          -- posted / skipped
    pepper_url TEXT,
    note TEXT,
    updated_at TEXT NOT NULL
);
"""


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


class Store:
    def __init__(self, path: str | Path):
        path = Path(path)
        if str(path) != ":memory:":
            path.parent.mkdir(parents=True, exist_ok=True)
        self.db = sqlite3.connect(str(path))
        self.db.row_factory = sqlite3.Row
        self.db.executescript(SCHEMA)

    def close(self) -> None:
        self.db.close()

    # -- deals ------------------------------------------------------------
    def upsert_deals(self, deals: Iterable[Deal]) -> tuple[int, int]:
        """Store deals. Returns (new, updated)."""
        new = updated = 0
        now = _now()
        with self.db:
            for deal in deals:
                row = self.db.execute("SELECT data FROM deals WHERE key=?", (deal.key,)).fetchone()
                payload = json.dumps(deal.to_dict(), ensure_ascii=False)
                if row is None:
                    self.db.execute(
                        "INSERT INTO deals(key, source, data, first_seen, last_seen) VALUES (?,?,?,?,?)",
                        (deal.key, deal.source, payload, now, now),
                    )
                    new += 1
                else:
                    self.db.execute(
                        "UPDATE deals SET data=?, last_seen=? WHERE key=?", (payload, now, deal.key)
                    )
                    updated += 1
                last = self.db.execute(
                    "SELECT price FROM price_history WHERE key=? ORDER BY seen_at DESC LIMIT 1",
                    (deal.key,),
                ).fetchone()
                if last is None or abs(last["price"] - deal.price) > 1e-9:
                    self.db.execute(
                        "INSERT INTO price_history(key, price, seen_at) VALUES (?,?,?)",
                        (deal.key, deal.price, now),
                    )
        return new, updated

    def deals(self, since: str | None = None) -> list[Deal]:
        sql = "SELECT data FROM deals"
        args: tuple = ()
        if since:
            sql += " WHERE last_seen >= ?"
            args = (since,)
        return [Deal.from_dict(json.loads(r["data"])) for r in self.db.execute(sql, args)]

    def get_deal(self, key: str) -> Deal | None:
        row = self.db.execute("SELECT data FROM deals WHERE key=?", (key,)).fetchone()
        return Deal.from_dict(json.loads(row["data"])) if row else None

    def first_seen(self, key: str) -> str | None:
        row = self.db.execute("SELECT first_seen FROM deals WHERE key=?", (key,)).fetchone()
        return row["first_seen"] if row else None

    def price_history(self, key: str) -> list[tuple[str, float]]:
        rows = self.db.execute(
            "SELECT seen_at, price FROM price_history WHERE key=? ORDER BY seen_at", (key,)
        )
        return [(r["seen_at"], r["price"]) for r in rows]

    # -- pepper index -----------------------------------------------------
    def upsert_threads(self, threads: Iterable[PepperThread]) -> int:
        n = 0
        now = _now()
        with self.db:
            for t in threads:
                existing = self.db.execute(
                    "SELECT title, url, merchant, price, published_at, expired, link_host, origin "
                    "FROM pepper_threads WHERE thread_id=?",
                    (t.thread_id,),
                ).fetchone()
                if existing is not None and t.origin == "merchant":
                    # Merchant pages only give a slug; never overwrite a real title.
                    t = PepperThread(
                        thread_id=t.thread_id,
                        title=existing["title"],
                        url=existing["url"],
                        merchant=t.merchant,
                        expired=bool(existing["expired"]),
                        origin=existing["origin"] or "merchant",
                    )
                # Keep richer data we already had (e.g. merchant from RSS when a
                # merchant page only gave us a slug).
                merchant = t.merchant or (existing["merchant"] if existing else None)
                price = t.price if t.price is not None else (existing["price"] if existing else None)
                published = (
                    t.published_at.isoformat()
                    if t.published_at
                    else (existing["published_at"] if existing else None)
                )
                link_host = t.link_host or (existing["link_host"] if existing else None)
                self.db.execute(
                    """INSERT INTO pepper_threads(thread_id, title, url, merchant, price, published_at,
                                                  expired, link_host, origin, updated_at)
                       VALUES (?,?,?,?,?,?,?,?,?,?)
                       ON CONFLICT(thread_id) DO UPDATE SET
                         title=excluded.title, url=excluded.url, merchant=excluded.merchant,
                         price=excluded.price, published_at=excluded.published_at,
                         expired=excluded.expired, link_host=excluded.link_host,
                         origin=excluded.origin, updated_at=excluded.updated_at""",
                    (
                        t.thread_id,
                        t.title,
                        t.url,
                        merchant,
                        price,
                        published,
                        int(t.expired),
                        link_host,
                        t.origin,
                        now,
                    ),
                )
                n += 1
        return n

    def threads(self) -> Iterator[PepperThread]:
        for r in self.db.execute("SELECT * FROM pepper_threads"):
            yield PepperThread(
                thread_id=r["thread_id"],
                title=r["title"],
                url=r["url"],
                merchant=r["merchant"],
                price=r["price"],
                published_at=datetime.fromisoformat(r["published_at"]) if r["published_at"] else None,
                expired=bool(r["expired"]),
                link_host=r["link_host"],
                origin=r["origin"] or "rss",
            )

    def thread_count(self) -> int:
        return self.db.execute("SELECT COUNT(*) FROM pepper_threads").fetchone()[0]

    # -- draft status -----------------------------------------------------
    def set_status(self, key: str, status: str, pepper_url: str | None = None, note: str | None = None) -> None:
        with self.db:
            self.db.execute(
                """INSERT INTO draft_status(key, status, pepper_url, note, updated_at) VALUES (?,?,?,?,?)
                   ON CONFLICT(key) DO UPDATE SET status=excluded.status, pepper_url=excluded.pepper_url,
                   note=excluded.note, updated_at=excluded.updated_at""",
                (key, status, pepper_url, note, _now()),
            )

    def status(self, key: str) -> str | None:
        row = self.db.execute("SELECT status FROM draft_status WHERE key=?", (key,)).fetchone()
        return row["status"] if row else None
