"""Оценка качества на размеченном наборе (поле `expected` у письма).

Метрики: точность категории, точность релевантности и точность по каждому полю.
Позволяет сравнивать режимы rules / llm / hybrid на одном наборе данных.
"""
from __future__ import annotations

import json
from pathlib import Path

from .models import Email
from .pipeline import Pipeline
from .sources import _parse_dt


def _actual(r) -> dict:
    return {
        "category": r.category.value,
        "origin_iata": r.origin.iata if r.origin else None,
        "destination_iata": r.destination.iata if r.destination else None,
        "date_from": r.flight_date.date_from if r.flight_date else None,
        "weight_kg": r.weight.kg if r.weight else None,
        "cargo_type": r.cargo.type if r.cargo else None,
    }


def evaluate(path: Path, pipeline: Pipeline) -> int:
    items = [x for x in json.loads(path.read_text(encoding="utf-8")) if "expected" in x]
    stats: dict[str, list[int]] = {}
    errors = []
    for item in items:
        email = Email(body=item["body"], received_at=_parse_dt(item.get("received_at")))
        actual = _actual(pipeline.process(email))
        exp = item["expected"]
        rel_ok = (exp["category"] in ("cargo_request", "request_update")) == \
                 (actual["category"] in ("cargo_request", "request_update"))
        stats.setdefault("relevance", []).append(int(rel_ok))
        for key, value in exp.items():
            ok = actual.get(key) == value
            stats.setdefault(key, []).append(int(ok))
            if not ok:
                errors.append(f"  #{item.get('message_id')}: {key}: ожидалось {value!r}, получено {actual.get(key)!r}")
    print(f"Режим: {pipeline.mode}, писем: {len(items)}")
    for key, vals in stats.items():
        print(f"  {key:<18} {sum(vals)}/{len(vals)}  ({100 * sum(vals) / len(vals):.0f}%)")
    if errors:
        print("Расхождения:\n" + "\n".join(errors))
    return 0 if not errors else 1
