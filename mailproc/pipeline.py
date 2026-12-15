"""Конвейер обработки: выбор стратегии анализа и объединение результатов.

Режимы:
    rules  — только правила (по умолчанию, работает без сети);
    llm    — только LLM;
    hybrid — сначала правила; LLM вызывается лишь для «трудных» писем
             (низкая уверенность или неполная заявка) и дополняет пустые поля.
"""
from __future__ import annotations

import logging
from typing import Optional

from .llm import LLMAnalyzer
from .models import Email, ExtractionResult
from .rules import RuleBasedAnalyzer

log = logging.getLogger(__name__)

FIELDS = ("origin", "destination", "flight_date", "weight", "cargo")


class Pipeline:
    def __init__(self, mode: str = "rules", llm: Optional[LLMAnalyzer] = None, threshold: float = 0.6) -> None:
        if mode not in {"rules", "llm", "hybrid"}:
            raise ValueError(f"Неизвестный режим: {mode}")
        self.mode = mode
        self.rules = RuleBasedAnalyzer()
        self.llm = llm or (LLMAnalyzer() if mode != "rules" else None)
        self.threshold = threshold

    def process(self, email: Email) -> ExtractionResult:
        if self.mode == "llm":
            return self.llm.analyze(email)  # type: ignore[union-attr]
        result = self.rules.analyze(email)
        if self.mode == "hybrid" and self._is_hard(result):
            try:
                result = self._merge(result, self.llm.analyze(email))  # type: ignore[union-attr]
            except Exception as exc:  # LLM недоступна — остаёмся на правилах
                log.warning("LLM недоступна, используется результат правил: %s", exc)
                result.signals.append(f"llm_error: {exc}")
        return result

    def _is_hard(self, r: ExtractionResult) -> bool:
        return r.confidence < self.threshold or (r.is_relevant and bool(r.missing_fields))

    @staticmethod
    def _merge(rules: ExtractionResult, llm: ExtractionResult) -> ExtractionResult:
        # Категория: доверяем LLM, если правила не уверены.
        base = llm if rules.confidence < 0.6 and llm.confidence >= rules.confidence else rules
        base.signals = rules.signals + llm.signals
        if base.is_relevant:
            for f in FIELDS:  # пустые поля добираем из второго источника
                if getattr(base, f) is None:
                    other = llm if base is rules else rules
                    setattr(base, f, getattr(other, f))
        base.method = "hybrid"
        return base.finalize()
