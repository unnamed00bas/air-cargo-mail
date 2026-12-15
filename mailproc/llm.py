"""LLM-анализатор через любой OpenAI-совместимый API (OpenAI, Ollama, vLLM, LM Studio,
YandexGPT/GigaChat через совместимые шлюзы).

Ключевой принцип: LLM возвращает только «сырые» строки (как в письме),
а нормализация (кг, IATA, ISO-даты) выполняется тем же детерминированным кодом,
что и в правилах. Так формат данных стабилен, а галлюцинации в числах видны.

Настройка через переменные окружения:
    LLM_BASE_URL  (по умолчанию http://localhost:11434/v1 — локальная Ollama)
    LLM_API_KEY   (для Ollama можно не задавать)
    LLM_MODEL     (например, qwen2.5:7b-instruct или gpt-4o-mini)
"""
from __future__ import annotations

import json
import os
import urllib.request
from typing import Any, Callable, Optional

from .extractors import classify_cargo, extract_date, parse_weight, resolve_location
from .models import Category, Email, ExtractionResult

SYSTEM_PROMPT = """Ты — оператор отдела продаж авиакомпании, обрабатывающий входящую почту.
Определи категорию письма и, если это заявка на грузовую авиаперевозку или уточнение к ней,
извлеки параметры. Значения бери ДОСЛОВНО из письма, ничего не придумывай; если параметра нет — null.

Категории:
- cargo_request — запрос расчёта/бронирования грузовой авиаперевозки;
- request_update — уточнение/изменение параметров ранее направленной заявки;
- shipment_status — статус, розыск, AWB по уже отправленному грузу;
- documents — документооборот; invoice — счета и оплата; marketing — конференции, рассылки; other — прочее.

Ответь строго JSON-объектом:
{"category": "...", "confidence": 0..1, "origin": str|null, "destination": str|null,
 "date_text": str|null, "weight_text": str|null, "cargo_text": str|null, "reason": "кратко, почему"}"""


def _default_transport(payload: dict[str, Any]) -> dict[str, Any]:
    base = os.getenv("LLM_BASE_URL", "http://localhost:11434/v1").rstrip("/")
    req = urllib.request.Request(
        f"{base}/chat/completions", data=json.dumps(payload).encode(), method="POST",
        headers={"Content-Type": "application/json", "Authorization": f"Bearer {os.getenv('LLM_API_KEY', 'none')}"})
    with urllib.request.urlopen(req, timeout=float(os.getenv("LLM_TIMEOUT", "60"))) as resp:
        return json.loads(resp.read())


class LLMAnalyzer:
    name = "llm"

    def __init__(self, model: Optional[str] = None,
                 transport: Optional[Callable[[dict[str, Any]], dict[str, Any]]] = None) -> None:
        self.model = model or os.getenv("LLM_MODEL", "qwen2.5:7b-instruct")
        self.transport = transport or _default_transport

    @staticmethod
    def configured() -> bool:
        return bool(os.getenv("LLM_MODEL") or os.getenv("LLM_BASE_URL"))

    def ask(self, email: Email) -> dict[str, Any]:
        payload = {
            "model": self.model,
            "temperature": 0,
            "response_format": {"type": "json_object"},
            "messages": [
                {"role": "system", "content": SYSTEM_PROMPT},
                {"role": "user", "content": f"Дата получения письма: {email.received_at.date().isoformat()}\n"
                                            f"Тема: {email.subject}\nТекст:\n{email.body}"},
            ],
        }
        raw = self.transport(payload)
        content = raw["choices"][0]["message"]["content"]
        content = content.strip().removeprefix("```json").removeprefix("```").removesuffix("```")
        return json.loads(content)

    def analyze(self, email: Email) -> ExtractionResult:
        data = self.ask(email)
        try:
            category = Category(data.get("category", "other"))
        except ValueError:
            category = Category.OTHER
        result = ExtractionResult(category=category, confidence=float(data.get("confidence") or 0.5),
                                  method=self.name, signals=[f"llm: {data.get('reason', '')}"])
        if category.is_relevant:
            result.origin = resolve_location(data.get("origin") or "")
            result.destination = resolve_location(data.get("destination") or "")
            result.weight = parse_weight(data.get("weight_text") or "")
            result.cargo = classify_cargo(data["cargo_text"]) if data.get("cargo_text") else None
            if data.get("date_text"):
                result.flight_date = extract_date(data["date_text"], email.received_at)
        return result.finalize()
