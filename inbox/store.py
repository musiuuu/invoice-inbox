"""Keeps every document and decision in one SQLite file. A file already seen is never processed again."""

import csv
import hashlib
import json
import sqlite3
from collections.abc import Iterable
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime
from pathlib import Path

from .checks import Problem, check, load_suppliers
from .read import Invoice, Reader, Reading

COLUMNS = ["file", "supplier", "number", "date", "due_date", "currency", "subtotal", "tax", "total", "approved_by"]


class Store:
    def __init__(self, folder: Path):
        folder.mkdir(parents=True, exist_ok=True)
        self.folder = folder
        self.db = sqlite3.connect(folder / "inbox.db", check_same_thread=False)
        self.db.row_factory = sqlite3.Row
        self.db.execute("""create table if not exists documents (
            hash text primary key, file text, path text, status text check (status in ('ready','review','approved',
            'rejected')), invoice text, problems text, decided_at text)""")

    def seen(self, digest: str) -> bool:
        return self.db.execute("select 1 from documents where hash = ?", (digest,)).fetchone() is not None

    def all(self, *statuses: str) -> list[dict]:
        marks = ",".join("?" * len(statuses))
        rows = self.db.execute(f"select * from documents where status in ({marks}) order by file", statuses)
        return [
            dict(r)
            | {"invoice": json.loads(r["invoice"]) if r["invoice"] else None, "problems": json.loads(r["problems"])}
            for r in rows
        ]

    def add(self, digest: str, path: Path, reading: Reading, suppliers: dict) -> list[Problem]:
        earlier = [
            (d["file"], Invoice(**d["invoice"])) for d in self.all("ready", "review", "approved") if d["invoice"]
        ]
        problems = [Problem("reading", text) for text in reading.doubts]
        if reading.invoice:
            problems += check(reading.invoice, suppliers, earlier)
        with self.db:
            self.db.execute(
                "insert or ignore into documents values (?,?,?,?,?,?,null)",
                (
                    digest,
                    path.name,
                    str(path.resolve()),
                    "review" if problems else "ready",
                    reading.invoice.model_dump_json() if reading.invoice else None,
                    json.dumps([{"code": p.code, "text": p.text} for p in problems], ensure_ascii=False),
                ),
            )
        return problems

    def decide(self, digest: str, approve: bool) -> bool:
        """Records a person's decision. Only works once, and only on something waiting."""
        with self.db:
            changed = self.db.execute(
                "update documents set status = ?, decided_at = ? where hash = ? and status = 'review'",
                ("approved" if approve else "rejected", datetime.now(UTC).isoformat(timespec="seconds"), digest),
            )
        self.export()
        return changed.rowcount == 1

    def export(self) -> Path:
        """Rewrites the spreadsheet from the database, so running it twice can't add a row twice."""
        path, draft = self.folder / "approved.csv", self.folder / "approved.csv.part"
        with draft.open("w", newline="", encoding="utf-8-sig") as file:
            writer = csv.writer(file)
            writer.writerow(COLUMNS)
            for d in self.all("ready", "approved"):
                row = (d["invoice"] or {}) | {
                    "file": d["file"],
                    "approved_by": "a person" if d["status"] == "approved" else "checks",
                }
                writer.writerow([safe(row.get(c)) for c in COLUMNS])
        draft.replace(path)
        return path


def safe(value: str | None) -> str:
    """Stops text from a supplier's PDF running as a formula when the spreadsheet is opened."""
    text = value or ""
    risky = text[:1] in ("=", "+", "@", "\t", "\r") or (text[:1] == "-" and not text[1:2].isdigit())
    return "'" + text if risky else text


def process(paths: Iterable[Path], store: Store, supplier_file: Path, reader: Reader, workers: int = 4) -> dict:
    """Reads new files side by side, then checks them one at a time in name order so duplicates are always caught."""
    new, skipped = {}, 0
    for path in sorted(paths):
        digest = hashlib.sha256(path.read_bytes()).hexdigest()
        if digest in new or store.seen(digest):
            skipped += 1
        else:
            new[digest] = path
    suppliers, result = load_suppliers(supplier_file), {"new": 0, "ready": 0, "review": 0, "already_seen": skipped}
    result |= {"tokens_in": 0, "tokens_out": 0}
    with ThreadPoolExecutor(workers) as pool:
        for (digest, path), reading in zip(new.items(), pool.map(reader.read, new.values()), strict=True):
            problems = store.add(digest, path, reading, suppliers)
            result["new"] += 1
            result["review" if problems else "ready"] += 1
            result["tokens_in"] += reading.tokens_in
            result["tokens_out"] += reading.tokens_out
    store.export()
    return result
