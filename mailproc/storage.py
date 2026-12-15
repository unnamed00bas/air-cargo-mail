"""Хранилище результатов: SQLite (из коробки, без сервера).

Плоские колонки — для SQL-запросов и выгрузки в CRM/BI; полный JSON — для аудита.
Повторная обработка того же письма (message_id) обновляет запись, а не дублирует её.
Для перехода на PostgreSQL достаточно заменить этот модуль (интерфейс Repository).
"""
from __future__ import annotations

import csv
import json
import sqlite3
from datetime import datetime
from pathlib import Path
from typing import Any, Iterable

from .models import Email, ExtractionResult

SCHEMA = """
CREATE TABLE IF NOT EXISTS processed_emails (
    message_id      TEXT PRIMARY KEY,
    sender          TEXT,
    subject         TEXT,
    body            TEXT NOT NULL,
    received_at     TEXT,
    processed_at    TEXT NOT NULL,
    category        TEXT NOT NULL,
    is_relevant     INTEGER NOT NULL,
    confidence      REAL,
    method          TEXT,
    origin          TEXT,
    origin_iata     TEXT,
    destination     TEXT,
    destination_iata TEXT,
    date_from       TEXT,
    date_to         TEXT,
    date_precision  TEXT,
    date_raw        TEXT,
    weight_kg       REAL,
    weight_raw      TEXT,
    cargo_type      TEXT,
    cargo_raw       TEXT,
    cargo_flags     TEXT,
    missing_fields  TEXT,
    needs_review    INTEGER,
    result_json     TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_relevant ON processed_emails(is_relevant, category);
"""

EXPORT_COLUMNS = ["message_id", "received_at", "sender", "category", "confidence", "origin", "origin_iata",
                  "destination", "destination_iata", "date_from", "date_to", "date_precision", "weight_kg",
                  "cargo_type", "cargo_raw", "cargo_flags", "missing_fields", "needs_review", "body"]


class Repository:
    def __init__(self, path: str | Path = "out/results.db") -> None:
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.conn = sqlite3.connect(self.path, check_same_thread=False)
        self.conn.row_factory = sqlite3.Row
        self.conn.executescript(SCHEMA)

    def exists(self, message_id: str) -> bool:
        return self.conn.execute("SELECT 1 FROM processed_emails WHERE message_id=?", (message_id,)).fetchone() is not None

    def save(self, email: Email, r: ExtractionResult) -> None:
        fd, w, c = r.flight_date, r.weight, r.cargo
        row = {
            "message_id": email.message_id, "sender": email.sender, "subject": email.subject, "body": email.body,
            "received_at": email.received_at.isoformat(), "processed_at": datetime.now().astimezone().isoformat(),
            "category": r.category.value, "is_relevant": int(r.is_relevant), "confidence": round(r.confidence, 2),
            "method": r.method,
            "origin": r.origin.name if r.origin else None, "origin_iata": r.origin.iata if r.origin else None,
            "destination": r.destination.name if r.destination else None,
            "destination_iata": r.destination.iata if r.destination else None,
            "date_from": fd.date_from if fd else None, "date_to": fd.date_to if fd else None,
            "date_precision": fd.precision if fd else None, "date_raw": fd.raw if fd else None,
            "weight_kg": w.kg if w else None, "weight_raw": w.raw if w else None,
            "cargo_type": c.type if c else None, "cargo_raw": c.raw if c else None,
            "cargo_flags": ",".join(c.flags) if c else None,
            "missing_fields": ",".join(r.missing_fields), "needs_review": int(r.needs_review),
            "result_json": json.dumps(r.to_dict(), ensure_ascii=False),
        }
        cols = ", ".join(row)
        marks = ", ".join(f":{k}" for k in row)
        self.conn.execute(f"INSERT OR REPLACE INTO processed_emails ({cols}) VALUES ({marks})", row)
        self.conn.commit()

    def list(self, relevant_only: bool = False) -> list[dict[str, Any]]:
        sql = "SELECT * FROM processed_emails"
        if relevant_only:
            sql += " WHERE is_relevant=1"
        sql += " ORDER BY received_at, message_id"
        return [dict(r) for r in self.conn.execute(sql)]

    def export(self, out: str | Path, fmt: str = "json", relevant_only: bool = False) -> Path:
        out = Path(out)
        out.parent.mkdir(parents=True, exist_ok=True)
        rows = self.list(relevant_only)
        if fmt == "csv":
            with out.open("w", newline="", encoding="utf-8-sig") as f:  # BOM — чтобы Excel открыл кириллицу
                writer = csv.DictWriter(f, fieldnames=EXPORT_COLUMNS, extrasaction="ignore", delimiter=";")
                writer.writeheader()
                writer.writerows(rows)
        else:
            payload: Iterable[Any] = [{**json.loads(r["result_json"]), "message_id": r["message_id"],
                                       "sender": r["sender"], "received_at": r["received_at"], "body": r["body"]}
                                      for r in rows]
            out.write_text(json.dumps(list(payload), ensure_ascii=False, indent=2), encoding="utf-8")
        return out
