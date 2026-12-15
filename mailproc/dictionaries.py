"""Справочники: города/аэропорты, типы грузов, маркеры категорий.

В промышленной версии справочник локаций заменяется полной базой
(например, OurAirports / IATA), а маркеры — обученным классификатором.
"""
from __future__ import annotations

import re

# (каноническое имя, код IATA города/аэропорта, страна, regex словоформ RU/EN)
CITIES: list[tuple[str, str, str, str]] = [
    ("Москва", "MOW", "RU", r"москв\w*|moscow"),
    ("Санкт-Петербург", "LED", "RU", r"санкт-петербург\w*|петербург\w*|питер\w*|st\.?\s?petersburg"),
    ("Казань", "KZN", "RU", r"казан[ьиюе]\w*|kazan"),
    ("Новосибирск", "OVB", "RU", r"новосибирск\w*|novosibirsk"),
    ("Екатеринбург", "SVX", "RU", r"екатеринбург\w*|yekaterinburg|ekaterinburg"),
    ("Красноярск", "KJA", "RU", r"красноярск\w*|krasnoyarsk"),
    ("Владивосток", "VVO", "RU", r"владивосток\w*|vladivostok"),
    ("Хабаровск", "KHV", "RU", r"хабаровск\w*|khabarovsk"),
    ("Самара", "KUF", "RU", r"самар[аыуе]\b|samara"),
    ("Сочи", "AER", "RU", r"сочи|sochi"),
    ("Минеральные Воды", "MRV", "RU", r"минеральн\w*\s+вод\w*|mineralnye vody"),
    ("Ереван", "EVN", "AM", r"ереван\w*|yerevan"),
    ("Ташкент", "TAS", "UZ", r"ташкент\w*|tashkent"),
    ("Бишкек", "FRU", "KG", r"бишкек\w*|bishkek"),
    ("Алматы", "ALA", "KZ", r"алмат[аы]\w*|almaty"),
    ("Астана", "NQZ", "KZ", r"астан\w*|astana"),
    ("Баку", "GYD", "AZ", r"баку|baku"),
    ("Тбилиси", "TBS", "GE", r"тбилиси|tbilisi"),
    ("Минск", "MSQ", "BY", r"минск\w*|minsk"),
    ("Стамбул", "IST", "TR", r"стамбул\w*|istanbul"),
    ("Дубай", "DXB", "AE", r"дуба[йиеюя]\w*|dubai"),
    ("Пекин", "BJS", "CN", r"пекин\w*|beijing"),
    ("Шанхай", "SHA", "CN", r"шанха[йяюе]\w*|shanghai"),
    ("Гонконг", "HKG", "HK", r"гонконг\w*|hong\s?kong"),
    ("Гуанчжоу", "CAN", "CN", r"гуанчжоу|guangzhou"),
    ("Дели", "DEL", "IN", r"дели\b|delhi"),
    ("Франкфурт", "FRA", "DE", r"франкфурт\w*|frankfurt"),
]

# Коды аэропортов -> город
AIRPORTS: dict[str, str] = {
    "SVO": "Москва", "DME": "Москва", "VKO": "Москва", "ZIA": "Москва",
    "LED": "Санкт-Петербург", "KZN": "Казань", "OVB": "Новосибирск", "SVX": "Екатеринбург",
    "KJA": "Красноярск", "VVO": "Владивосток", "KHV": "Хабаровск", "KUF": "Самара",
    "AER": "Сочи", "MRV": "Минеральные Воды", "EVN": "Ереван", "TAS": "Ташкент",
    "FRU": "Бишкек", "ALA": "Алматы", "NQZ": "Астана", "GYD": "Баку", "TBS": "Тбилиси",
    "MSQ": "Минск", "IST": "Стамбул", "SAW": "Стамбул", "DXB": "Дубай", "DWC": "Дубай",
    "PEK": "Пекин", "PKX": "Пекин", "PVG": "Шанхай", "SHA": "Шанхай", "HKG": "Гонконг",
    "CAN": "Гуанчжоу", "DEL": "Дели", "FRA": "Франкфурт",
}

# (нормализованный тип, regex, флаги). Порядок важен: специфичные выше общих.
CARGO_TYPES: list[tuple[str, str, list[str]]] = [
    ("Медицинское оборудование", r"медицинск\w*\s+оборудован\w*|medical\s+equipment", []),
    ("Фармацевтика", r"фармацевт\w*(?:\s+\w+)?|лекарств\w*|медикамент\w*|pharma\w*", ["temperature_control"]),
    ("Промышленное оборудование", r"промышленн\w*\s+оборудован\w*|станк\w*|industrial\s+equipment|machinery", []),
    ("Опасный груз", r"опасн\w*\s+груз\w*|dangerous\s+goods|\bdgr?\b|литиев\w*\s+\w+|lithium\s+\w+", ["dangerous"]),
    ("Скоропортящийся груз", r"скоропортящ\w*(?:\s+груз\w*)?|perishable\w*(?:\s+cargo)?", ["perishable"]),
    ("Продукты питания", r"продукт\w*\s+питани\w*|фрукт\w*|овощ\w*|рыб\w*|морепродукт\w*|мяс\w*|food\w*|seafood", ["perishable"]),
    ("Живые животные", r"живы\w*\s+животн\w*|live\s+animals", ["live_animals"]),
    ("Ценный груз", r"ценн\w*\s+груз\w*|драгоценн\w*|valuable\s+cargo", ["valuable"]),
    ("Автозапчасти", r"автозапчаст\w*|запчаст\w*|auto\s*parts|spare\s+parts|car\s+parts", []),
    ("Электроника", r"электрони\w*|бытов\w*\s+техник\w*|electronic\w*", []),
    ("Текстиль", r"текстил\w*(?:\s+продукц\w*)?|одежд\w*|ткан[ьи]\w*|textile\w*|garments|apparel", []),
    ("Оборудование", r"оборудован\w*|equipment", []),
]

# Маркеры намерения «рассчитать / перевезти»
REQUEST_INTENT = [
    r"рассчита\w*", r"расч[её]т\w*", r"стоимост\w*", r"\bставк\w*", r"котировк\w*", r"тариф\w*",
    r"нужн\w*\s+(?:организовать\s+)?перевозк\w*", r"интересует\s+(?:возможност\w*\s+)?перевозк\w*",
    r"просим\s+(?:организовать|перевезти|забронировать)", r"забронировать", r"перевезти",
    r"quot(?:e|ation)\w*", r"\brates?\b", r"\bprice\b", r"\bbook(?:ing)?\b", r"\bship(?:ment)?\b",
    r"\bfreight\b", r"\bcharter\b", r"перевозк\w*", r"чартер\w*",
]

# Маркеры уточнения к существующей заявке
UPDATE_MARKERS = [
    r"ранее\s+направленн\w*", r"по\s+(?:нашему\s+|вашему\s+)?(?:ранее|предыдущ\w*)", r"уточняем",
    r"изменил\w*", r"корректир\w*", r"вместо", r"previous(?:ly)?\s+(?:sent\s+)?(?:request|inquiry)",
    r"\bamend\w*", r"\brevised\b", r"\bchanged\b",
]

# Маркеры нерелевантных категорий
NEGATIVE_MARKERS: dict[str, list[str]] = {
    "shipment_status": [r"\bawb\b", r"\d{3}-\d{8}", r"статус\w*", r"не\s+получен\w*", r"где\s+(?:наш\s+)?груз",
                        r"отследить", r"\btrack\w*", r"\bstatus\b", r"розыск\w*"],
    "documents": [r"документ\w*", r"подтверд\w*\s+получени\w*", r"во\s+вложени\w*", r"скан\w*", r"оригинал\w*",
                  r"\bdocuments?\b", r"\battached\b", r"доверенност\w*", r"договор\w*"],
    "invoice": [r"сч[её]т\b|сч[её]та\b|сч[её]том\b|сч[её]ту\b|сч[её]т-фактур\w*", r"оплат\w*", r"\binvoice\w*",
                r"\bpayment\w*", r"акт\w*\s+сверк\w*", r"задолженност\w*", r"реквизит\w*"],
    "marketing": [r"конференц\w*", r"приглаша\w*", r"выставк\w*", r"вебинар\w*", r"форум\w*", r"рассылк\w*",
                  r"\bconference\b", r"\bwebinar\b", r"\bexhibition\b", r"unsubscribe", r"отписаться"],
}

DATE_UNKNOWN_MARKERS = [
    r"дат\w*\s+(?:пока\s+)?(?:уточня\w*|не\s+определен\w*|уточним)", r"\btbd\b", r"\btba\b",
    r"to\s+be\s+(?:confirmed|advised)", r"date\s+(?:is\s+)?not\s+(?:yet\s+)?(?:confirmed|fixed)",
]


def compile_any(patterns: list[str]) -> re.Pattern[str]:
    return re.compile("|".join(f"(?:{p})" for p in patterns), re.IGNORECASE)
