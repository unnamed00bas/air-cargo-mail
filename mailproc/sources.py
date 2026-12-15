"""Источники писем: JSON-файл, .eml/.txt файлы или каталог с ними.

Следующий шаг развития — IMAP/Exchange/Graph-коннектор с тем же интерфейсом
(итератор объектов Email).
"""
from __future__ import annotations

import json
from datetime import datetime
from email import policy
from email.parser import BytesParser
from email.utils import parsedate_to_datetime
from pathlib import Path
from typing import Iterator

from .models import Email


def _parse_dt(value: str | None) -> datetime:
    if not value:
        return datetime.now().astimezone()
    return datetime.fromisoformat(value)


def from_json(path: Path) -> Iterator[Email]:
    for item in json.loads(path.read_text(encoding="utf-8")):
        yield Email(body=item["body"], subject=item.get("subject", ""), sender=item.get("sender", ""),
                    received_at=_parse_dt(item.get("received_at")), message_id=item.get("message_id", ""))


def from_eml(path: Path) -> Email:
    msg = BytesParser(policy=policy.default).parse(path.open("rb"))
    part = msg.get_body(preferencelist=("plain", "html"))
    body = part.get_content() if part else ""
    received = parsedate_to_datetime(msg["Date"]) if msg["Date"] else datetime.now().astimezone()
    return Email(body=body, subject=str(msg["Subject"] or ""), sender=str(msg["From"] or ""),
                 received_at=received, message_id=str(msg["Message-ID"] or ""))


def load(path: str | Path) -> Iterator[Email]:
    path = Path(path)
    if path.is_dir():
        for p in sorted(path.iterdir()):
            if p.suffix.lower() in {".json", ".eml", ".txt"}:
                yield from load(p)
    elif path.suffix.lower() == ".json":
        yield from from_json(path)
    elif path.suffix.lower() == ".eml":
        yield from_eml(path)
    else:
        yield Email(body=path.read_text(encoding="utf-8"), subject=path.stem)
