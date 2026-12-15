"""Детерминированные извлекатели параметров: маршрут, дата, вес, тип груза.

Эти же функции используются для нормализации ответа LLM, поэтому формат
результата не зависит от того, кто извлёк сырые значения.
"""
from __future__ import annotations

import re
from datetime import date, datetime, timedelta
from typing import Optional

from .dictionaries import AIRPORTS, CARGO_TYPES, CITIES, DATE_UNKNOWN_MARKERS, compile_any
from .models import Cargo, FlightDate, Location, Weight

# ---------------------------------------------------------------- локации
_CITY_RE = [(name, iata, country, re.compile(rf"(?<![\w-])(?:{rx})(?![\w])", re.IGNORECASE))
            for name, iata, country, rx in CITIES]
_CITY_BY_NAME = {name: (iata, country) for name, iata, country, _ in CITIES}
_AIRPORT_RE = re.compile(r"(?<![A-Z0-9])(" + "|".join(AIRPORTS) + r")(?![A-Z0-9])")
_DASH_BETWEEN = re.compile(r"^\s*(?:[-–—/]|->|→|=>)\s*$")
_ORIGIN_PREP = re.compile(r"(?:^|\s)(?:из|изо|от|с|from|ex)\s+$", re.IGNORECASE)
_DEST_PREP = re.compile(r"(?:^|\s)(?:в|во|до|на|to|into)\s+$", re.IGNORECASE)


def resolve_location(raw: str) -> Optional[Location]:
    """Приводит название города/код аэропорта к каноническому виду."""
    raw = (raw or "").strip()
    if not raw:
        return None
    code = raw.upper()
    if code in AIRPORTS:
        city = AIRPORTS[code]
        return Location(name=city, iata=code, country=_CITY_BY_NAME.get(city, (None, None))[1], raw=raw)
    for name, iata, country, rx in _CITY_RE:
        if rx.search(raw):
            return Location(name=name, iata=iata, country=country, raw=raw)
    return Location(name=raw, raw=raw)  # неизвестный город: сохраняем как есть


def _find_mentions(text: str) -> list[tuple[int, int, Location]]:
    found: list[tuple[int, int, Location]] = []
    for m in _AIRPORT_RE.finditer(text):
        found.append((m.start(), m.end(), resolve_location(m.group(1))))  # type: ignore[arg-type]
    for name, iata, country, rx in _CITY_RE:
        for m in rx.finditer(text):
            found.append((m.start(), m.end(), Location(name=name, iata=iata, country=country, raw=m.group(0))))
    found.sort(key=lambda x: (x[0], -(x[1] - x[0])))
    result: list[tuple[int, int, Location]] = []
    for item in found:  # убираем пересечения
        if not result or item[0] >= result[-1][1]:
            result.append(item)
    return result


def extract_route(text: str) -> tuple[Optional[Location], Optional[Location]]:
    mentions = _find_mentions(text)
    if not mentions:
        return None, None
    # 1) явная пара через тире: «Москва — Ереван», «SVO–DXB»
    for (s1, e1, a), (s2, e2, b) in zip(mentions, mentions[1:]):
        if _DASH_BETWEEN.match(text[e1:s2]) and a.name != b.name:
            return a, b
    # 2) по предлогам: «из Казани в Новосибирск», «from Istanbul to Tashkent»
    origin = dest = None
    for start, _end, loc in mentions:
        before = text[max(0, start - 8):start]
        if origin is None and _ORIGIN_PREP.search(before):
            origin = loc
        elif dest is None and _DEST_PREP.search(before):
            dest = loc
    # 3) добираем по порядку упоминания
    rest = [loc for _, _, loc in mentions if loc is not origin and loc is not dest]
    if origin is None and rest and (dest is None or rest[0].name != dest.name):
        origin = rest.pop(0)
    if dest is None and rest:
        cand = next((r for r in rest if not origin or r.name != origin.name), None)
        dest = cand
    if origin and dest and origin.name == dest.name:
        dest = None
    return origin, dest


# ---------------------------------------------------------------- вес
_NUM = r"(\d{1,3}(?:[ \u00a0]\d{3})+|\d+(?:[.,]\d+)?)"
_UNIT = r"(тонн\w*|тн|т|кг|килограмм\w*|kgs?|tonnes?|tons?|mt|t)(?![\w])"
_WEIGHT_RE = re.compile(rf"{_NUM}\s*{_UNIT}", re.IGNORECASE)
_WEIGHT_CHANGE_RE = re.compile(
    rf"(?:с|from)\s+{_NUM}\s*(?:{_UNIT})?\s+(?:до|на|to)\s+{_NUM}\s*{_UNIT}", re.IGNORECASE)


def _to_number(s: str) -> float:
    return float(s.replace(" ", "").replace("\u00a0", "").replace(",", "."))


def _to_kg(value: float, unit: str) -> float:
    unit = unit.lower()
    if unit.startswith(("кг", "кило", "kg")):
        return value
    return value * 1000  # тонны


def extract_weight(text: str) -> tuple[Optional[Weight], Optional[re.Match[str]]]:
    m = _WEIGHT_CHANGE_RE.search(text)
    if m:
        old_v, old_unit, new_v, new_unit = m.groups()
        return Weight(kg=_to_kg(_to_number(new_v), new_unit), raw=m.group(0),
                      previous_kg=_to_kg(_to_number(old_v), old_unit or new_unit)), m
    m = _WEIGHT_RE.search(text)
    if m:
        return Weight(kg=_to_kg(_to_number(m.group(1)), m.group(2)), raw=m.group(0)), m
    return None, None


def parse_weight(raw: str) -> Optional[Weight]:
    return extract_weight(raw)[0] if raw else None


# ---------------------------------------------------------------- тип груза
_CARGO_RE = [(label, re.compile(rf"(?<![\w])(?:{rx})", re.IGNORECASE), flags) for label, rx, flags in CARGO_TYPES]
_EXPLICIT_CARGO = re.compile(r"(?:груз|cargo|commodity)\s*[—–:\-]\s*([^.,;\n]+)", re.IGNORECASE)
_STOP_WORDS = {"из", "в", "во", "до", "по", "на", "для", "с", "from", "to", "for", "ex", "via"}


def _phrase_after_weight(text: str, weight_match: Optional[re.Match[str]]) -> Optional[str]:
    if not weight_match:
        return None
    tail = re.split(r"[.,;:!?()\n]", text[weight_match.end():], maxsplit=1)[0]
    words: list[str] = []
    for w in tail.split():
        if w.lower() in _STOP_WORDS or not re.match(r"^[^\W\d_][\w-]*$", w):
            if words or w.lower() not in {"of"}:
                break
            continue
        words.append(w)
        if len(words) == 4:
            break
    return " ".join(words) or None


def classify_cargo(raw: str) -> Cargo:
    for label, rx, flags in _CARGO_RE:
        if rx.search(raw):
            return Cargo(type=label, raw=raw, flags=list(flags))
    return Cargo(type="Генеральный груз", raw=raw)


def extract_cargo(text: str, weight_match: Optional[re.Match[str]] = None) -> Optional[Cargo]:
    explicit = _EXPLICIT_CARGO.search(text)
    if explicit:
        return classify_cargo(explicit.group(1).strip())
    for label, rx, flags in _CARGO_RE:
        m = rx.search(text)
        if m:
            return Cargo(type=label, raw=m.group(0), flags=list(flags))
    phrase = _phrase_after_weight(text, weight_match)
    return classify_cargo(phrase) if phrase else None


# ---------------------------------------------------------------- дата
_RU_MONTHS = {"январ": 1, "феврал": 2, "март": 3, "апрел": 4, "ма": 5, "июн": 6, "июл": 7, "август": 8,
              "сентябр": 9, "октябр": 10, "ноябр": 11, "декабр": 12}
_EN_MONTHS = {m: i + 1 for i, m in enumerate(
    ["jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"])}

_DATE_NUMERIC = re.compile(r"(?<!\d)(\d{1,2})[./](\d{1,2})(?:[./](\d{2,4}))?(?!\d)")
_DATE_RU = re.compile(r"(?<!\d)(\d{1,2})\s+(январ|феврал|март|апрел|ма[йя]|июн|июл|август|сентябр|октябр|ноябр|декабр)"
                      r"[а-я]*(?:\s+(\d{4}))?", re.IGNORECASE)
_DATE_EN_DM = re.compile(r"(?<!\d)(\d{1,2})(?:st|nd|rd|th)?[\s-]+(jan|feb|mar|apr|may|jun|jul|aug|sept?|oct|nov|dec)"
                         r"[a-z]*\.?(?:[\s,-]+(\d{4}))?", re.IGNORECASE)
_DATE_EN_MD = re.compile(r"\b(jan|feb|mar|apr|may|jun|jul|aug|sept?|oct|nov|dec)[a-z]*\.?\s+(\d{1,2})(?:st|nd|rd|th)?"
                         r"(?:,?\s+(\d{4}))?", re.IGNORECASE)
_DATE_ISO = re.compile(r"\b(\d{4})-(\d{2})-(\d{2})\b")
_UNKNOWN_DATE = compile_any(DATE_UNKNOWN_MARKERS)
_RELATIVE = [
    (re.compile(r"послезавтра|day\s+after\s+tomorrow", re.I), "day+2"),
    (re.compile(r"завтра|tomorrow", re.I), "day+1"),
    (re.compile(r"(?:на\s+)?следующ\w*\s+недел\w*|next\s+week", re.I), "next_week"),
    (re.compile(r"(?:на\s+)?(?:этой|текущей)\s+недел\w*|this\s+week", re.I), "this_week"),
    (re.compile(r"(?:в\s+)?следующ\w*\s+месяц\w*|next\s+month", re.I), "next_month"),
    (re.compile(r"через\s+(\d+)\s+(?:дн|день)\w*|in\s+(\d+)\s+days", re.I), "in_days"),
]


def _build(y: Optional[str], m: int, d: int, ref: date) -> tuple[Optional[date], bool]:
    inferred = y is None
    year = ref.year if y is None else int(y) + (2000 if len(y) == 2 else 0)
    try:
        result = date(year, m, d)
    except ValueError:
        return None, False
    if inferred and result < ref:  # «3 ноября», а ноябрь уже прошёл -> следующий год
        result = date(year + 1, m, d)
    return result, inferred


def extract_date(text: str, received_at: datetime) -> Optional[FlightDate]:
    ref = received_at.date()
    candidates: list[tuple[int, FlightDate]] = []

    for m in _DATE_ISO.finditer(text):
        dt, inf = _build(m.group(1), int(m.group(2)), int(m.group(3)), ref)
        if dt:
            candidates.append((m.start(), FlightDate(dt.isoformat(), dt.isoformat(), "exact", m.group(0), inf)))
    for m in _DATE_NUMERIC.finditer(text):
        # «9.5 т» — это вес, а не 9 мая: без года принимаем только формат ДД.ММ
        if m.group(3) is None and (len(m.group(2)) != 2 or _WEIGHT_RE.match(text, m.start())):
            continue
        dt, inf = _build(m.group(3), int(m.group(2)), int(m.group(1)), ref)
        if dt:
            candidates.append((m.start(), FlightDate(dt.isoformat(), dt.isoformat(), "exact", m.group(0), inf)))
    for m in _DATE_RU.finditer(text):
        month = next(v for k, v in _RU_MONTHS.items() if m.group(2).lower().startswith(k))
        dt, inf = _build(m.group(3), month, int(m.group(1)), ref)
        if dt:
            candidates.append((m.start(), FlightDate(dt.isoformat(), dt.isoformat(), "exact", m.group(0), inf)))
    for rx, (di, mi, yi) in ((_DATE_EN_DM, (1, 2, 3)), (_DATE_EN_MD, (2, 1, 3))):
        for m in rx.finditer(text):
            month = _EN_MONTHS[m.group(mi).lower()[:3]]
            dt, inf = _build(m.group(yi), month, int(m.group(di)), ref)
            if dt:
                candidates.append((m.start(), FlightDate(dt.isoformat(), dt.isoformat(), "exact", m.group(0), inf)))
    if candidates:
        candidates.sort(key=lambda c: c[0])
        return candidates[0][1]

    for rx, kind in _RELATIVE:
        m = rx.search(text)
        if not m:
            continue
        if kind.startswith("day+"):
            d = ref + timedelta(days=int(kind[-1]))
            return FlightDate(d.isoformat(), d.isoformat(), "exact", m.group(0), True)
        if kind == "next_week":
            start = ref + timedelta(days=7 - ref.weekday())
            return FlightDate(start.isoformat(), (start + timedelta(days=6)).isoformat(), "range", m.group(0), True)
        if kind == "this_week":
            end = ref + timedelta(days=6 - ref.weekday())
            return FlightDate(ref.isoformat(), end.isoformat(), "range", m.group(0), True)
        if kind == "next_month":
            first = (ref.replace(day=1) + timedelta(days=32)).replace(day=1)
            last = (first + timedelta(days=32)).replace(day=1) - timedelta(days=1)
            return FlightDate(first.isoformat(), last.isoformat(), "range", m.group(0), True)
        if kind == "in_days":
            d = ref + timedelta(days=int(m.group(1) or m.group(2)))
            return FlightDate(d.isoformat(), d.isoformat(), "exact", m.group(0), True)

    m = _UNKNOWN_DATE.search(text)
    if m:
        return FlightDate(precision="unknown", raw=m.group(0))
    return None
