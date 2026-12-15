"""Модели данных: входящее письмо и результат его обработки."""
from __future__ import annotations

import hashlib
from dataclasses import asdict, dataclass, field
from datetime import datetime
from enum import Enum
from typing import Any, Optional


class Category(str, Enum):
    CARGO_REQUEST = "cargo_request"      # новая заявка / запрос ставки на авиаперевозку
    REQUEST_UPDATE = "request_update"    # уточнение к ранее направленной заявке
    SHIPMENT_STATUS = "shipment_status"  # статус отправки, AWB, розыск груза
    DOCUMENTS = "documents"              # документооборот
    INVOICE = "invoice"                  # счета, оплата, сверки
    MARKETING = "marketing"              # конференции, рассылки, приглашения
    OTHER = "other"

    @property
    def is_relevant(self) -> bool:
        return self in (Category.CARGO_REQUEST, Category.REQUEST_UPDATE)


CATEGORY_TITLES = {
    Category.CARGO_REQUEST: "Заявка на авиаперевозку",
    Category.REQUEST_UPDATE: "Уточнение к заявке",
    Category.SHIPMENT_STATUS: "Статус отправки",
    Category.DOCUMENTS: "Документы",
    Category.INVOICE: "Счёт / оплата",
    Category.MARKETING: "Маркетинг / мероприятия",
    Category.OTHER: "Прочее",
}


@dataclass
class Email:
    body: str
    subject: str = ""
    sender: str = ""
    received_at: datetime = field(default_factory=lambda: datetime.now().astimezone())
    message_id: str = ""

    def __post_init__(self) -> None:
        if not self.message_id:
            digest = hashlib.sha256(f"{self.sender}|{self.subject}|{self.body}".encode()).hexdigest()
            self.message_id = f"sha256:{digest[:24]}"

    @property
    def text(self) -> str:
        return f"{self.subject}\n{self.body}".strip()


@dataclass
class Location:
    name: str                    # каноническое название города
    iata: Optional[str] = None   # код города/аэропорта IATA
    country: Optional[str] = None
    raw: str = ""                # как написано в письме


@dataclass
class FlightDate:
    date_from: Optional[str] = None   # ISO-дата
    date_to: Optional[str] = None     # ISO-дата (для диапазона)
    precision: str = "unknown"        # exact | range | unknown
    raw: Optional[str] = None
    year_inferred: bool = False       # год не указан и был достроен по дате письма


@dataclass
class Weight:
    kg: float
    raw: str
    previous_kg: Optional[float] = None   # для уточнений «вес изменился с X до Y»


@dataclass
class Cargo:
    type: str                         # нормализованная категория груза
    raw: str                          # формулировка из письма
    flags: list[str] = field(default_factory=list)  # perishable, dangerous, temperature_control...


@dataclass
class ExtractionResult:
    category: Category
    confidence: float
    origin: Optional[Location] = None
    destination: Optional[Location] = None
    flight_date: Optional[FlightDate] = None
    weight: Optional[Weight] = None
    cargo: Optional[Cargo] = None
    method: str = "rules"                       # rules | llm | hybrid
    signals: list[str] = field(default_factory=list)  # объяснение решения
    missing_fields: list[str] = field(default_factory=list)
    needs_review: bool = False

    @property
    def is_relevant(self) -> bool:
        return self.category.is_relevant

    def finalize(self) -> "ExtractionResult":
        """Пересчитывает недостающие поля и признак ручной проверки."""
        missing: list[str] = []
        if self.is_relevant:
            if not (self.origin and self.destination):
                missing.append("route")
            if not self.flight_date or self.flight_date.precision == "unknown":
                missing.append("flight_date")
            if not self.weight:
                missing.append("weight")
            if not self.cargo:
                missing.append("cargo_type")
        self.missing_fields = missing
        self.needs_review = (
            self.confidence < 0.6
            or self.category == Category.REQUEST_UPDATE      # надо связать с исходной заявкой
            or (self.category == Category.CARGO_REQUEST and bool(missing))
        )
        return self

    def to_dict(self) -> dict[str, Any]:
        d = asdict(self)
        d["category"] = self.category.value
        d["category_title"] = CATEGORY_TITLES[self.category]
        d["is_relevant"] = self.is_relevant
        d["confidence"] = round(self.confidence, 2)
        return d
