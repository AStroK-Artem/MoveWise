"""Примеры планирования переезда. Интернет и запущенная Ollama не требуются."""

import unittest
from datetime import date
from pathlib import Path
from unittest.mock import patch

from streamlit.testing.v1 import AppTest

import ai_assistant as ai
import preparation as prep
from calculations import calculate, load_cities, prices_for


class ForecastTests(unittest.TestCase):
    def setUp(self):
        self.today = date(2026, 12, 20)
        self.cities = load_cities()
        self.plan = dict(origin="Москва", destination="Казань", adults=2, children=0, pets=0,
                         months=3, saved=240000, contribution=55000, date=None,
                         future=None, level="Базовый")
        self.prices = prices_for(self.cities, "Москва", "Казань")

    def result(self, **fields):
        return calculate(self.plan | fields, self.prices, self.today)

    def test_no_deadline_or_income(self):
        r = self.result()
        self.assertEqual((r["total"], r["gap"], r["wait"]), (374600, 134600, 3))
        self.assertIsNone(r["required"])
        self.assertIsNone(r["shortfall"])
        self.assertIsNone(r["free"])
        self.assertEqual(self.result(future=0)["free"], -92300)
        data = ai.context(self.plan, r, self.cities)
        self.assertEqual(data["Месяц достижения цели"], "Март 2027")
        for key in ["Успевают к сроку", "Доход сейчас", "Расходы сейчас", "Доход после переезда",
                    "Остаток в месяц после переезда", "Месяц переезда"]:
            self.assertNotIn(key, data)

    def test_target_month(self):
        r = self.result(date=date(2027, 2, 1))
        self.assertEqual((r["periods"], r["required"], r["shortfall"]), (2, 67300, 24600))
        self.assertEqual(r, self.result(date=date(2027, 2, 28)))
        self.assertEqual(self.result(date=date(2032, 1, 1))["periods"], 61)
        r = self.result(date=date(2026, 12, 1))
        self.assertEqual((r["periods"], r["required"], r["shortfall"]), (0, None, 134600))

    def test_no_contributions(self):
        self.assertIsNone(self.result(contribution=0)["wait"])
        self.assertEqual(self.result(contribution=0, saved=374600)["wait"], 0)
        with self.assertRaises(ValueError):
            self.result(contribution=-1)

    def test_child_totals(self):
        base = self.result()
        r = self.result(children=1)
        self.assertEqual((r["kids_monthly"], r["kids_once"], r["kids_total"]), (29200, 6850, 94450))
        self.assertEqual((r["total"], r["monthly"], r["wait"]), (469050, 121500, 5))
        self.assertEqual(self.result(children=2)["total"], base["total"] + 2 * r["kids_total"])
        self.assertEqual(self.result(pets=1)["total"], 387600)
        self.prices.update(child_food=7000, child_transport=0, child_ticket=2000, child_documents=0)
        self.assertEqual(base, self.result())
        self.assertEqual(self.result(children=2)["total"], base["total"] + 2 * (17000 * 3 + 2000))

    def test_custom_prices(self):
        r = self.result(level="Свой", rates={"rent": 50, "fun": 0, "food": 80}, children=1)
        self.assertEqual((r["amounts"]["rent"], r["amounts"]["deposit"]), (18500, 18500))
        self.assertEqual((r["kids"]["food"], r["amounts"]["food"]), (13200, 39600))
        self.assertEqual(r["amounts"]["fun"], 0)
        with self.assertRaises(ValueError):
            self.result(level="Свой", rates={"rent": -1})


class PlannerScreenTests(unittest.TestCase):
    def setUp(self):
        import currency as fx
        rates = patch("currency.get_rates", return_value=(fx.BASE, "ЦБ РФ · " + fx.BASE_DATE))
        rates.start()
        self.addCleanup(rates.stop)
        self.a = AppTest.from_file(str(Path(__file__).with_name("app.py")), default_timeout=20).run()
        self.assertFalse(self.a.exception)

    def html(self):
        self.assertFalse(self.a.exception)
        return "".join(h.value for h in self.a.get("html"))

    def test_switch_income(self):
        a = self.a
        self.assertFalse(any(t.key in ("income", "expenses", "future") for t in a.text_input))
        a.text_input(key="contribution").set_value("10000").run()
        self.assertIn("14 мес.", self.html())
        a.segmented_control(key="saving_mode").select("По доходам и расходам").run()
        self.assertIn("3 мес.", self.html())
        a.toggle(key="future_known").set_value(True).run()
        self.assertEqual(a.text_input(key="future").value, "")
        a.text_input(key="future").set_value("150000").run()
        a.toggle(key="future_known").set_value(False).run()
        a.button(key="monitoring").click().run()
        self.assertNotIn("57 700 ₽", self.html())
        self.assertTrue(any("остаток не рассчитан" in msg.value for msg in a.info))
        a.button(key="route").click().run()
        a.segmented_control(key="saving_mode").select("Знаю, сколько могу откладывать").run()
        self.assertIn("14 мес.", self.html())

    def test_choose_month_and_reset(self):
        a = self.a
        self.assertFalse(a.date_input)
        a.segmented_control(key="timing").select("Выбрать месяц и год").run()
        year = date.today().year + 6
        a.selectbox(key="target_year").select(year).run()
        a.selectbox(key=f"target_month-{year}").select(1).run()
        self.assertEqual(a.session_state["plan"]["date"], date(year, 1, 1))
        a.segmented_control(key="timing").select("Когда смогу переехать?").run()
        self.assertIsNone(a.session_state["plan"]["date"])
        self.assertFalse(any(box.label in ("Год", "Месяц") for box in a.selectbox))

    def test_children_and_scenario(self):
        a = self.a
        key = "('Москва', 'Казань'):"
        a.number_input(key="children").set_value(1).run()
        self.assertIn("29 200 ₽", self.html())
        a.toggle(key=key + "kids_rates").set_value(True).run()
        a.text_input(key=key + "child_transport").set_value("0").run()
        self.assertIn("460 950 ₽", self.html())
        a.button(key="monitoring").click().run()
        self.assertIn("26 500 ₽", self.html())
        a.button(key="route").click().run()
        a.number_input(key="children").set_value(0).run()
        self.assertIn("374 600 ₽", self.html())
        self.assertNotIn("Дети в бюджете", self.html())
        a.segmented_control(key="level").select("Свой").run()
        a.slider(key="rate-rent").set_value(50).run()
        self.assertIn("300 600 ₽", self.html())
        a.segmented_control(key="level").select("Базовый").run()
        self.assertIn("374 600 ₽", self.html())

    @patch("ai_assistant.status", return_value=(False, "Нет Ollama"))
    def test_buttons(self, _):
        a = self.a
        a.number_input(key="pets").set_value(1).run()
        a.button(key="auto_awesome").click().run()
        self.assertTrue(any(box.label == prep.LANGUAGE for box in a.expander))
        buttons = [b.label for b in a.button]
        self.assertIn("Как перевезти питомца?", buttons)
        self.assertIn("Сколько стоит перевезти питомца?", buttons)
        a.button(key="route").click().run()
        a.selectbox(key="destination").select("Калгари").run()
        a.button(key="auto_awesome").click().run()
        self.assertTrue(any(b.label == prep.LANGUAGE for b in a.button))
        self.assertTrue(any(box.label == "Цель переезда" for box in a.selectbox))
        self.assertFalse(a.exception)
