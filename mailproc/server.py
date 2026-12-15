"""Минимальный HTTP API (стандартная библиотека, без зависимостей).

POST /api/process   {"body": "...", "subject": "...", "sender": "..."}  -> результат
GET  /api/emails?relevant=1                                             -> сохранённые записи
GET  /health
"""
from __future__ import annotations

import json
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlparse

from .models import Email
from .pipeline import Pipeline
from .storage import Repository


def serve(pipeline: Pipeline, repo: Repository, host: str = "127.0.0.1", port: int = 8000) -> None:
    class Handler(BaseHTTPRequestHandler):
        def _send(self, code: int, payload: object) -> None:
            data = json.dumps(payload, ensure_ascii=False, indent=2).encode()
            self.send_response(code)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def do_GET(self) -> None:  # noqa: N802
            url = urlparse(self.path)
            if url.path == "/health":
                return self._send(200, {"status": "ok", "mode": pipeline.mode})
            if url.path == "/api/emails":
                relevant = parse_qs(url.query).get("relevant", ["0"])[0] == "1"
                rows = repo.list(relevant)
                return self._send(200, [json.loads(r["result_json"]) | {"message_id": r["message_id"],
                                                                         "body": r["body"]} for r in rows])
            self._send(404, {"error": "not found"})

        def do_POST(self) -> None:  # noqa: N802
            if urlparse(self.path).path != "/api/process":
                return self._send(404, {"error": "not found"})
            try:
                data = json.loads(self.rfile.read(int(self.headers.get("Content-Length", 0))) or b"{}")
                email = Email(body=data["body"], subject=data.get("subject", ""), sender=data.get("sender", ""))
            except (KeyError, ValueError) as exc:
                return self._send(400, {"error": f"bad request: {exc}"})
            result = pipeline.process(email)
            repo.save(email, result)
            self._send(200, {"message_id": email.message_id, **result.to_dict()})

    print(f"API: http://{host}:{port}  (режим {pipeline.mode})")
    ThreadingHTTPServer((host, port), Handler).serve_forever()
