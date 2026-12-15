import json
import tempfile
import unittest
from datetime import datetime
from pathlib import Path

from mailproc.extractors import extract_date, extract_route, extract_weight
from mailproc.llm import LLMAnalyzer
from mailproc.models import Category, Email
from mailproc.pipeline import Pipeline
from mailproc.sources import load
from mailproc.storage import Repository

DATA = Path(__file__).resolve().parent.parent / "data" / "emails.json"
REF = datetime.fromisoformat("2026-10-20T10:00:00+03:00")


class ExamplesTest(unittest.TestCase):
    """Все 10 писем из задания сверяются с эталоном из data/emails.json."""

    def test_examples(self):
        pipe = Pipeline("rules")
        for item in json.loads(DATA.read_text(encoding="utf-8")):
            r = pipe.process(Email(body=item["body"], received_at=REF))
            exp = item["expected"]
            with self.subTest(item["message_id"]):
                self.assertEqual(r.category.value, exp["category"])
                if "weight_kg" in exp:
                    self.assertEqual(r.weight.kg if r.weight else None, exp["weight_kg"])
                if "origin_iata" in exp:
                    self.assertEqual(r.origin.iata if r.origin else None, exp["origin_iata"])
                    self.assertEqual(r.destination.iata if r.destination else None, exp["destination_iata"])
                if "date_from" in exp:
                    self.assertEqual(r.flight_date.date_from if r.flight_date else None, exp["date_from"])
                if "cargo_type" in exp:
                    self.assertEqual(r.cargo.type, exp["cargo_type"])


class ExtractorsTest(unittest.TestCase):
    def test_weight_variants(self):
        self.assertEqual(extract_weight("груз 1 200 кг")[0].kg, 1200)
        self.assertEqual(extract_weight("9.5 т")[0].kg, 9500)
        w = extract_weight("вес изменился с 8 до 9,5 тонн")[0]
        self.assertEqual((w.kg, w.previous_kg), (9500, 8000))

    def test_decimal_weight_is_not_date(self):
        self.assertIsNone(extract_date("всего 9.5 т", REF))

    def test_year_rollover(self):
        self.assertEqual(extract_date("вылет 3 марта", REF).date_from, "2027-03-03")

    def test_unknown_date(self):
        self.assertEqual(extract_date("Дату пока уточняем", REF).precision, "unknown")

    def test_route_by_prepositions_reversed(self):
        o, d = extract_route("в Новосибирск из Казани")
        self.assertEqual((o.iata, d.iata), ("KZN", "OVB"))

    def test_nedeli_is_not_delhi(self):
        self.assertEqual(extract_route("до конца недели"), (None, None))

    def test_dostavki_is_not_a_rate_request(self):
        body = "Просьба уточнить статус доставки по AWB 123-45678901. Груз до сих пор не получен."
        r = Pipeline("rules").process(Email(body=body, received_at=REF))
        self.assertEqual(r.category, Category.SHIPMENT_STATUS)
        self.assertNotIn("ставки", " ".join(r.signals))
        self.assertGreaterEqual(r.confidence, 0.6)

    def test_unknown_date_is_not_counted_as_found(self):
        body = "Интересует перевозка 14 тонн текстиля из Ташкента в Бишкек. Дату пока уточняем."
        r = Pipeline("rules").process(Email(body=body, received_at=REF))
        self.assertIn("дата=нет", " ".join(r.signals))
        self.assertEqual(r.flight_date.precision, "unknown")


def fake_llm(answer: dict):
    calls = []

    def transport(payload):
        calls.append(payload)
        return {"choices": [{"message": {"content": json.dumps(answer, ensure_ascii=False)}}]}
    return LLMAnalyzer(model="fake", transport=transport), calls


class HybridTest(unittest.TestCase):
    def test_llm_called_only_for_hard_cases_and_normalized(self):
        llm, calls = fake_llm({"category": "cargo_request", "confidence": 0.8, "origin": "Минск",
                               "destination": "Баку", "date_text": "12.11.2026", "weight_text": "2 т",
                               "cargo_text": "лекарства", "reason": "запрос ставки"})
        pipe = Pipeline("hybrid", llm=llm)
        # простое письмо — LLM не нужна
        pipe.process(Email(body="Просим рассчитать 12 тонн оборудования из Казани в Новосибирск 29.10.2026",
                           received_at=REF))
        self.assertEqual(len(calls), 0)
        # трудное письмо — правила не уверены, LLM дополняет, код нормализует
        r = pipe.process(Email(body="Нужно отправить партию лекарств в Баку, подробности во вложении",
                               received_at=REF))
        self.assertEqual(len(calls), 1)
        self.assertEqual(r.method, "hybrid")
        self.assertEqual(r.category, Category.CARGO_REQUEST)
        self.assertEqual(r.weight.kg, 2000)
        self.assertEqual(r.destination.iata, "GYD")
        self.assertIn("temperature_control", r.cargo.flags)

    def test_llm_failure_falls_back_to_rules(self):
        def broken(_):
            raise ConnectionError("нет сети")
        pipe = Pipeline("hybrid", llm=LLMAnalyzer(transport=broken))
        r = pipe.process(Email(body="Здравствуйте, вопрос по сотрудничеству", received_at=REF))
        self.assertEqual(r.category, Category.OTHER)
        self.assertTrue(any("llm_error" in s for s in r.signals))


class StorageTest(unittest.TestCase):
    def test_idempotent_save_and_export(self):
        with tempfile.TemporaryDirectory() as tmp:
            repo = Repository(Path(tmp) / "t.db")
            try:
                pipe = Pipeline("rules")
                emails = list(load(DATA))
                for e in emails + emails:  # повторная обработка не плодит дубли
                    repo.save(e, pipe.process(e))
                self.assertEqual(len(repo.list()), 10)
                self.assertEqual(len(repo.list(relevant_only=True)), 6)
                out = repo.export(Path(tmp) / "r.csv", "csv", relevant_only=True)
                self.assertIn("KZN", out.read_text(encoding="utf-8-sig"))
            finally:
                repo.conn.close()


if __name__ == "__main__":
    unittest.main()
