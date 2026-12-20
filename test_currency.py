"""Проверка курсов, недоступного сервера и отображения валют без доступа в интернет."""

import unittest
from datetime import date
from decimal import Decimal
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

import requests
from streamlit.testing.v1 import AppTest

import currency as fx
from calculations import calculate, load_cities, prices_for


def example_xml():
    # Синтетический ответ с номиналами 1 и 100 и дробной частью через запятую.
    xml = '<?xml version="1.0" encoding="windows-1251"?><ValCurs Date="20.12.2026">'
    for code, nominal, value in [("CAD", 1, "60,0000"), ("GEL", 1, "31,0000"),
                                 ("AMD", 100, "24,0000"), ("RSD", 100, "76,0666"),
                                 ("KZT", 100, "18,0000")]:
        xml += (f"<Valute><CharCode>{code}</CharCode><Name>Валюта</Name>"
                f"<Nominal>{nominal}</Nominal><Value>{value}</Value></Valute>")
    return (xml + "</ValCurs>").encode("cp1251")


class ExchangeTests(unittest.TestCase):
    def test_nominals(self):
        day, rates = fx.parse_rates(example_xml())
        self.assertEqual(day, date(2026, 12, 20))
        self.assertEqual(rates["CAD"], 60)
        self.assertEqual(rates["KZT"], Decimal("0.18"))
        self.assertEqual(rates["RSD"], Decimal("0.760666"))
        self.assertEqual(fx.Quote("AMD", rates["AMD"]).rubles(1000), 240)
        self.assertEqual(fx.Quote("CAD", rates["CAD"]).local(108000), 1800)

    @patch("currency.requests.get")
    def test_refresh_and_offline(self, get):
        with TemporaryDirectory() as folder, patch("currency.CACHE", Path(folder) / "cb.xml"):
            get.side_effect = requests.Timeout
            rates, source = fx.get_rates()
            self.assertEqual(rates, fx.BASE)
            self.assertIn("резервная", source)
            get.side_effect = None
            get.return_value.content = example_xml()
            rates, source = fx.get_rates()
            self.assertEqual(source, "ЦБ РФ · 20.12.2026")
            self.assertEqual(rates["CAD"], 60)
            self.assertEqual(get.call_args.args, (fx.URL,))
            self.assertEqual(set(get.call_args.kwargs), {"timeout"})
            for bad in (b"<html>", example_xml().replace(b"CAD", b"XYZ"),
                        example_xml().replace(b"60,0000", b"NaN"),
                        example_xml().replace(b"100<", b"0<"),
                        example_xml().replace(b"20.12", b"18.12")):
                get.return_value.content = bad
                rates, source = fx.get_rates()
                self.assertIn("сохранённый", source)
                self.assertEqual(rates["CAD"], 60)
                self.assertEqual(fx.CACHE.read_bytes(), example_xml())
            get.side_effect = requests.ConnectionError
            self.assertEqual(fx.get_rates()[0]["CAD"], 60)
            fx.CACHE.write_bytes(b"broken")
            self.assertEqual(fx.get_rates()[0], fx.BASE)

    def test_local_prices_only(self):
        cities = load_cities()
        plan = dict(adults=2, children=1, pets=1, future=None, contribution=55000,
                    months=3, date=None, saved=240000, level="Базовый")
        results = []
        for value in (60, 70):
            q = fx.Quote("CAD", Decimal(value))
            prices = prices_for(cities, "Нижний Новгород", "Калгари", q,
                                {"rent": 1800, "child_food": Decimal("99.50"), "child_ticket": 1000})
            self.assertEqual(prices["rent"], 1800 * value)
            self.assertEqual(prices["child_food"], 995 * value // 10)
            r = calculate(plan, prices, date(2026, 12, 20))
            self.assertEqual(r["kids"]["ticket"], 1000)
            results.append(r)
        a, b = results
        self.assertLess(a["wait"], b["wait"])
        for key in ["documents", "ticket", "pet_ticket", "moving"]:
            self.assertEqual(a["amounts"][key], b["amounts"][key])
        for key in ["deposit", "rent", "setup", "transport", "pet"]:
            self.assertLess(a["amounts"][key], b["amounts"][key])

    def test_currency_for_each_city(self):
        cities = load_cities()
        self.assertEqual({row["currency"] for row in cities.values()}, set(fx.CODES.values()))
        for city, row in cities.items():
            prices = prices_for(cities, "Москва" if city != "Москва" else "Казань", city)
            self.assertTrue(all(type(n) is int for n in prices.values()))
        with self.assertRaises(ValueError):
            prices_for(cities, "Москва", "Белград", fx.Quote("CAD", Decimal(60)))


class CurrencyScreenTests(unittest.TestCase):
    def setUp(self):
        feed = patch("currency.get_rates", return_value=(fx.BASE, "ЦБ РФ · " + fx.BASE_DATE))
        self.refresh = feed.start()
        self.addCleanup(feed.stop)
        self.a = AppTest.from_file(str(Path(__file__).with_name("app.py")), default_timeout=20).run()
        self.assertFalse(self.a.exception)
        self.refresh.assert_not_called()
        self.a.selectbox(key="destination").select("Калгари").run()
        self.a.toggle(key="manual-CAD").set_value(True).run()
        self.a.text_input(key="rate-input-CAD").set_value("60").run()

    def html(self):
        self.assertFalse(self.a.exception)
        return "".join(h.value for h in self.a.get("html"))

    def test_rate_and_income(self):
        a = self.a
        a.toggle(key="future_known").set_value(True).run()
        a.text_input(key="salary-('Москва', 'Калгари', 'CAD')").set_value("5000").run()
        a.text_input(key="('Москва', 'Калгари'):rent").set_value("1 800,00").run()
        self.assertEqual(a.session_state["plan"]["future"], 300000)
        a.button(key="monitoring").click().run()
        self.assertIn("108 000 ₽ (≈ 1 800 CAD)", self.html())
        a.button(key="route").click().run()
        a.text_input(key="rate-input-CAD").set_value("70.00").run()
        self.assertEqual(a.session_state["plan"]["future"], 350000)
        a.button(key="monitoring").click().run()
        self.assertIn("126 000 ₽ (≈ 1 800 CAD)", self.html())
        a.button(key="route").click().run()
        a.segmented_control(key="salary-unit-CAD").select("RUB").run()
        self.assertIsNone(a.session_state["plan"]["future"])
        a.text_input(key="salary-('Москва', 'Калгари', 'RUB')").set_value("250000").run()
        a.text_input(key="rate-input-CAD").set_value("61,5").run()
        self.assertEqual(a.session_state["plan"]["future"], 250000)
        a.segmented_control(key="salary-unit-CAD").select("CAD").run()
        self.assertEqual(a.session_state["plan"]["future"], 307500)
        a.text_input(key="salary-('Москва', 'Калгари', 'CAD')").set_value("").run()
        self.assertIsNone(a.session_state["plan"]["future"])
        self.refresh.assert_called_once()

    def test_switch_and_refresh(self):
        a = self.a
        self.assertIn("4 000 CAD", self.html())
        for city, code in [("Белград", "RSD"), ("Ереван", "AMD"), ("Алматы", "KZT"), ("Тбилиси", "GEL")]:
            a.selectbox(key="destination").select(city).run()
            self.assertIn(f" {code})", self.html())
            self.assertNotIn(" CAD)", self.html())
        a.selectbox(key="destination").select("Казань").run()
        self.assertNotIn("≈", self.html())
        self.assertIn("374 600 ₽", self.html())
        a.selectbox(key="destination").select("Калгари").run()
        self.assertIn("4 000 CAD", self.html())
        a.toggle(key="manual-CAD").set_value(False).run()
        a.button(key="reload-fx").click().run()
        self.assertEqual(self.refresh.call_count, 2)
        self.assertIn("4 155,7 CAD", self.html())

    def test_invalid_rate(self):
        for raw in ("0", "-1", "nan", "0,0000001", ""):
            self.a.text_input(key="rate-input-CAD").set_value(raw).run()
            self.assertTrue(self.a.error)
            self.assertFalse(self.a.exception)
            self.assertNotIn("Необходимо для переезда", self.html())
