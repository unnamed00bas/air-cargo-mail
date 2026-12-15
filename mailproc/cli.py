"""Командная строка.

    python -m mailproc process data/emails.json          # обработать и сохранить
    python -m mailproc text "Просим рассчитать ..."       # разобрать одно письмо
    python -m mailproc list --relevant                    # показать сохранённое
    python -m mailproc export --format csv -o out/requests.csv --relevant
    python -m mailproc eval data/emails.json              # сверка с эталонной разметкой
    python -m mailproc serve --port 8000                  # HTTP API
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from . import sources
from .models import CATEGORY_TITLES, Category, Email, ExtractionResult
from .pipeline import Pipeline
from .storage import Repository


def _fmt(r: ExtractionResult) -> str:
    title = CATEGORY_TITLES[r.category]
    head = f"{'✔' if r.is_relevant else '·'} {title} [{r.category.value}], уверенность {r.confidence:.2f}, {r.method}"
    if not r.is_relevant:
        return head
    route = " → ".join(f"{p.name} ({p.iata})" if p and p.iata else (p.name if p else "?")
                       for p in (r.origin, r.destination))
    fd = r.flight_date
    if fd and fd.precision == "exact":
        when = fd.date_from + (" (год достроен)" if fd.year_inferred else "")
    elif fd and fd.precision == "range":
        when = f"{fd.date_from} … {fd.date_to} («{fd.raw}»)"
    else:
        when = f"не указана{f' («{fd.raw}»)' if fd and fd.raw else ''}"
    weight = (f"{r.weight.kg:g} кг" + (f" (было {r.weight.previous_kg:g} кг)" if r.weight.previous_kg else "")) \
        if r.weight else "—"
    cargo = f"{r.cargo.type} («{r.cargo.raw}»){' ' + ','.join(r.cargo.flags) if r.cargo.flags else ''}" \
        if r.cargo else "—"
    lines = [head, f"    маршрут: {route}", f"    дата:    {when}", f"    вес:     {weight}", f"    груз:    {cargo}"]
    if r.missing_fields:
        lines.append(f"    не хватает: {', '.join(r.missing_fields)}")
    if r.needs_review:
        lines.append("    ⚠ требуется проверка оператором")
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(prog="mailproc", description="Разбор входящих писем: заявки на авиаперевозку грузов")
    p.add_argument("--db", default="out/results.db", help="путь к SQLite-базе")
    p.add_argument("--mode", choices=["rules", "llm", "hybrid"], default="rules")
    sub = p.add_subparsers(dest="cmd", required=True)

    sp = sub.add_parser("process", help="обработать файл/каталог с письмами")
    sp.add_argument("path")
    sp.add_argument("--force", action="store_true", help="переобработать уже сохранённые письма")
    sp.add_argument("--json", action="store_true", help="вывести результат в JSON")

    st = sub.add_parser("text", help="разобрать одно письмо из аргумента")
    st.add_argument("body")

    sl = sub.add_parser("list", help="показать сохранённые результаты")
    sl.add_argument("--relevant", action="store_true")

    se = sub.add_parser("export", help="выгрузить результаты")
    se.add_argument("--format", choices=["json", "csv"], default="json")
    se.add_argument("-o", "--out", default="out/requests.json")
    se.add_argument("--relevant", action="store_true")

    sv = sub.add_parser("eval", help="сверить с эталоном (поле expected в JSON)")
    sv.add_argument("path")

    ss = sub.add_parser("serve", help="запустить HTTP API")
    ss.add_argument("--host", default="127.0.0.1")
    ss.add_argument("--port", type=int, default=8000)

    a = p.parse_args(argv)
    pipeline = Pipeline(mode=a.mode)

    if a.cmd == "text":
        email = Email(body=a.body)
        print(_fmt(pipeline.process(email)))
        return 0

    if a.cmd == "eval":
        from .evaluate import evaluate
        return evaluate(Path(a.path), pipeline)

    repo = Repository(a.db)
    if a.cmd == "process":
        results = []
        for i, email in enumerate(sources.load(a.path), 1):
            if not a.force and repo.exists(email.message_id):
                print(f"[{i}] пропущено (уже обработано): {email.message_id}")
                continue
            r = pipeline.process(email)
            repo.save(email, r)
            results.append({"message_id": email.message_id, **r.to_dict()})
            if not a.json:
                print(f"[{i}] {email.body[:90]}{'…' if len(email.body) > 90 else ''}\n{_fmt(r)}\n")
        if a.json:
            print(json.dumps(results, ensure_ascii=False, indent=2))
        rel = sum(1 for x in results if x["is_relevant"])
        print(f"Итого: обработано {len(results)}, релевантных {rel}. База: {repo.path}", file=sys.stderr)
    elif a.cmd == "list":
        for row in repo.list(a.relevant):
            print(f"{row['message_id']}  {row['category']:<16} {row['origin'] or '':<16} → "
                  f"{row['destination'] or '':<16} {row['date_from'] or '-':<10} "
                  f"{row['weight_kg'] or '':>8} кг  {row['cargo_type'] or ''}")
    elif a.cmd == "export":
        print(f"Сохранено: {repo.export(a.out, a.format, a.relevant)}")
    elif a.cmd == "serve":
        from .server import serve
        serve(pipeline, repo, a.host, a.port)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
