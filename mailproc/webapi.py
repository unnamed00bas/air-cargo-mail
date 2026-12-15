"""Точка входа для веб-демо: работает в браузере через Pyodide (тот же код, что и в CLI)."""
from __future__ import annotations

import json
from datetime import datetime

from .models import Email
from .pipeline import Pipeline

_pipeline = Pipeline("rules")


def analyze_json(body: str, subject: str = "", date_iso: str = "") -> str:
    """Принимает письмо и дату его получения (YYYY-MM-DD), возвращает результат в JSON."""
    received = (datetime.fromisoformat(f"{date_iso}T10:00:00+03:00") if date_iso
                else datetime.now().astimezone())
    result = _pipeline.process(Email(body=body, subject=subject, received_at=received))
    return json.dumps(result.to_dict(), ensure_ascii=False)
