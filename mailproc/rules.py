"""Анализатор на правилах: классификация + извлечение параметров.

Работает офлайн, мгновенно, бесплатно и объяснимо: в результате сохраняются
сработавшие сигналы (`signals`), по которым видно, почему принято решение.
"""
from __future__ import annotations

from .dictionaries import DATE_UNKNOWN_MARKERS, NEGATIVE_MARKERS, REQUEST_INTENT, UPDATE_MARKERS, compile_any
from .extractors import extract_cargo, extract_date, extract_route, extract_weight
from .models import Category, Email, ExtractionResult

_INTENT = compile_any(REQUEST_INTENT)
_UPDATE = compile_any(UPDATE_MARKERS)
_DATE_UNKNOWN = compile_any(DATE_UNKNOWN_MARKERS)
_NEGATIVE = {Category(k): compile_any(v) for k, v in NEGATIVE_MARKERS.items()}


class RuleBasedAnalyzer:
    name = "rules"

    def analyze(self, email: Email) -> ExtractionResult:
        text = email.text
        origin, dest = extract_route(text)
        weight, weight_match = extract_weight(text)
        cargo = extract_cargo(text, weight_match)
        flight_date = extract_date(text, email.received_at)

        intent_hits = sorted({m.group(0).lower() for m in _INTENT.finditer(text)})
        # «дату пока уточняем» — это про дату, а не уточнение к старой заявке
        update_text = _DATE_UNKNOWN.sub(" ", text)
        update_hits = sorted({m.group(0).lower() for m in _UPDATE.finditer(update_text)})
        negative = {cat: sorted({m.group(0).lower() for m in rx.finditer(text)}) for cat, rx in _NEGATIVE.items()}
        has_route = bool(origin and dest)
        has_date = bool(flight_date and flight_date.precision != "unknown")

        signals: list[str] = []
        if intent_hits:
            signals.append(f"намерение: {', '.join(intent_hits)}")
        if update_hits:
            signals.append(f"уточнение: {', '.join(update_hits)}")
        for cat, hits in negative.items():
            if hits:
                signals.append(f"{cat.value}: {', '.join(hits)}")
        signals.append(
            "параметры: " + ", ".join(f"{k}={'да' if v else 'нет'}" for k, v in
                                      (("маршрут", has_route), ("вес", weight), ("груз", cargo), ("дата", has_date))))

        # --- решение
        if update_hits and (weight or cargo or has_route) and not negative[Category.INVOICE]:
            category, confidence = Category.REQUEST_UPDATE, 0.7 + 0.1 * bool(weight) + 0.1 * bool(cargo)
        elif intent_hits and (weight or has_route):
            category = Category.CARGO_REQUEST
            confidence = 0.4 + 0.1 * min(len(intent_hits), 2) + 0.15 * bool(weight) + 0.15 * has_route \
                + 0.05 * has_date + 0.05 * bool(cargo)
        elif weight and has_route:
            category, confidence = Category.CARGO_REQUEST, 0.55  # параметры есть, явной просьбы нет
        else:
            best = max(negative.items(), key=lambda kv: len(kv[1]))
            if best[1]:
                category, confidence = best[0], 0.6 + 0.1 * min(len(best[1]), 3)
                if cargo or origin or dest or intent_hits:  # смешанные сигналы: похоже и на заявку
                    confidence = 0.5
                    signals.append("смешанные сигналы: есть признаки грузовой заявки")
            else:
                category, confidence = Category.OTHER, 0.4

        result = ExtractionResult(category=category, confidence=min(confidence, 0.99), signals=signals,
                                  method=self.name)
        if category.is_relevant:
            result.origin, result.destination = origin, dest
            result.weight, result.cargo, result.flight_date = weight, cargo, flight_date
        return result.finalize()
