"""Проверки на искусственных данных. Для тестов не нужен работающий сервер Ollama."""

import unittest
from datetime import date
from pathlib import Path
from unittest.mock import patch

import requests
from streamlit.testing.v1 import AppTest

import ai_assistant as ai
from calculations import LEVELS, add_months, calculate, checklist, load_cities, prices_for


class BudgetTests(unittest.TestCase):
    def setUp(self):
        self.today = date(2026, 12, 19)
        self.plan = dict(origin="Москва", destination="Казань", adults=2, children=1, pets=1,
                         months=3, level="Комфорт", saved=260000, income=190000,
                         expenses=145000, future=95000, date=date(2027, 6, 19))
        self.cities = load_cities()
        self.prices = prices_for(self.cities, "Москва", "Казань")

    def result(self, **changes):
        return calculate(self.plan | changes, self.prices, self.today)

    def test_cities_and_routes(self):
        expected = {"Москва", "Санкт-Петербург", "Нижний Новгород", "Казань", "Сочи",
                    "Екатеринбург", "Белград", "Нови-Сад", "Калгари", "Торонто",
                    "Ванкувер", "Тбилиси", "Ереван", "Алматы", "Астана"}
        self.assertTrue(expected <= self.cities.keys())
        for start in self.cities:
            for end in self.cities.keys() - {start}:
                prices = prices_for(self.cities, start, end)
                totals = [calculate(self.plan | {"level": level}, prices, self.today)["total"]
                          for level in LEVELS]
                self.assertLess(totals[0], totals[1])
                self.assertLess(totals[1], totals[2])
        self.assertNotEqual(prices_for(self.cities, "Сочи", "Казань")["ticket"], self.prices["ticket"])

    def test_family_and_deposit(self):
        r = self.result()
        self.assertEqual(r["monthly"], 37000 + 49500 + 8100 + 4900 + 1300 + 4200 + 6500 + 10000 + 3500)
        self.assertEqual(r["once"], 17250 + 20000 + 2500 + 3300 + 37000 + 27000)
        self.assertEqual((r["reserve"], r["total"], r["free"]), (375000, 482050, -30000))
        self.assertEqual(self.result(months=1)["total"], 232050)
        self.assertEqual(self.result(months=12)["reserve"], 1500000)

    def test_goal(self):
        r = self.result()
        self.assertEqual((r["gap"], r["savings"], r["ready"]), (222050, 45000, 53.9))
        self.assertEqual((r["wait"], r["goal"], r["required"]), (5, date(2027, 5, 19), 37009))
        self.assertIsNone(self.result(date=self.today)["required"])
        self.assertEqual(self.result(date=date(2027, 2, 18))["periods"], 1)
        self.assertEqual(add_months(date(2028, 1, 31), 1), date(2028, 2, 29))

    def test_no_income_or_goal_met(self):
        for income in (0, 145000):
            r = self.result(income=income)
            self.assertEqual((r["savings"], r["wait"], r["goal"]), (0, None, None))
        for saved in (482050, 600000):
            r = self.result(saved=saved, income=0)
            self.assertEqual((r["gap"], r["wait"], r["ready"], r["required"]), (0, 0, 100, 0))
            self.assertEqual(r["goal"], self.today)

    def test_spending_before_departure(self):
        plan = self.plan | dict(children=0, pets=0, saved=400000, income=110000, expenses=125000)
        r = self.result(**plan)
        self.assertEqual((r["total"], r["ready"], r["at_move"], r["shortfall"]),
                         (374600, 100, 310000, 64600))
        self.assertEqual(ai.context(plan, r, self.cities)["Успевают к сроку"], "нет")
        r = self.result(**(plan | dict(saved=464600)))
        self.assertEqual(r["shortfall"], 0)
        self.assertEqual(self.result(**(plan | dict(date=self.today)))["at_move"], 400000)

    def test_belgrade(self):
        p = self.plan | dict(origin="Нижний Новгород", destination="Белград", children=0,
                             income=180000, expenses=100000, saved=500000, future=150000,
                             date=date(2027, 9, 1))
        r = calculate(p, prices_for(self.cities, p["origin"], p["destination"]), self.today)
        self.assertEqual((r["total"], r["wait"], r["shortfall"], r["free"]), (796500, 4, 0, -5700))
        data = ai.context(p, r, self.cities)
        self.assertEqual(data["Успевают к сроку"], "да")
        self.assertIn("дефицит", data["Прогноз"])

    def test_incorrect_values(self):
        for change in (dict(adults=0), dict(children=-1), dict(pets=1.5), dict(months=13),
                       dict(months=0), dict(date=date(2025, 1, 1)), dict(date=None),
                       dict(saved=-1), dict(level="другое"), dict(income="сто")):
            with self.subTest(change=change), self.assertRaises(ValueError):
                self.result(**change)
        with self.assertRaises(ValueError):
            prices_for(self.cities, "Москва", "Москва")
        self.prices["rent"] = -1
        with self.assertRaises(ValueError):
            self.result()

    def test_conditional_tasks(self):
        simple = checklist(self.plan | dict(children=0, pets=0), False)
        family = checklist(self.plan, True)
        self.assertEqual(len(family), len(simple) + 4)

    def test_ollama_offline(self):
        with patch("requests.get", side_effect=requests.ConnectionError):
            self.assertFalse(ai.status()[0])
        with patch("requests.post", side_effect=requests.Timeout), self.assertRaises(RuntimeError):
            ai.analyze(ai.context(self.plan, self.result(), self.cities))


class InterfaceTests(unittest.TestCase):
    def setUp(self):
        path = Path(__file__).with_name("app.py")
        self.app = AppTest.from_file(str(path), default_timeout=20).run()
        self.assertFalse(self.app.exception)

    def visit(self, key):
        self.app.button(key=key).click().run()
        self.assertFalse(self.app.exception)

    def test_prices_and_plan(self):
        a = self.app
        a.text_input(key="saved").set_value("-1").run()
        self.assertTrue(a.error)
        a.text_input(key="saved").set_value("123456").run()
        self.assertEqual(a.text_input(key="saved").value, "123 456")
        a.segmented_control[0].select("Эконом").run()
        a.text_input(key="('Москва', 'Казань'):ticket").set_value("4500").run()
        self.visit("monitoring")
        self.assertEqual(len(a.get("plotly_chart")), 2)
        self.assertIn("9 000 ₽", "".join(h.value for h in a.get("html")))
        self.visit("route")
        self.assertEqual(a.session_state["plan"]["level"], "Эконом")
        self.assertEqual(a.text_input(key="saved").value, "123 456")
        a.button[0].click().run()
        self.assertEqual(a.session_state["edits"][("Москва", "Казань")], {})

    def test_comparison(self):
        self.visit("location_city")
        a = self.app
        a.multiselect[0].set_value(["Казань"]).run()
        self.assertTrue(a.info)
        a.multiselect[0].set_value(["Казань", "Сочи", "Ереван", "Алматы", "Торонто"]).run()
        for option in a.selectbox[0].options:
            a.selectbox[0].select(option).run()
            self.assertFalse(a.exception)
            self.assertEqual(len(a.get("plotly_chart")), 1)
            self.assertIn("Казань", a.success[0].value)

    def test_checklist_and_offline(self):
        a = self.app
        self.visit("fact_check")
        a.checkbox[0].check().run()
        self.assertGreater(a.get("progress")[0].value, 0)
        with patch("requests.get", side_effect=requests.ConnectionError):
            self.visit("auto_awesome")
            self.assertTrue(a.warning)
        self.visit("monitoring")
        self.assertIn("374 600 ₽", "".join(h.value for h in a.get("html")))
        self.visit("fact_check")
        self.assertTrue(a.checkbox[0].value)


if __name__ == "__main__":
    unittest.main()
