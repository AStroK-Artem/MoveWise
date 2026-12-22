"""Проверки на искусственных данных. Для тестов не нужен работающий сервер Ollama."""

import json
import unittest
from datetime import date
from pathlib import Path
from unittest.mock import patch

import requests
from streamlit.testing.v1 import AppTest

import ai_assistant as ai
import lookup
import preparation as prep
from calculations import LEVELS, add_months, calculate, checklist, load_cities, prices_for


class BudgetTests(unittest.TestCase):
    def setUp(self):
        self.today = date(2026, 12, 19)
        self.plan = dict(origin="Москва", destination="Казань", adults=2, children=1, pets=1,
                         months=3, level="Базовый", saved=260000, income=190000,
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
        self.assertEqual(self.result(date=date(2027, 2, 18))["periods"], 2)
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

    def test_no_children_or_pets(self):
        plan = self.plan | dict(children=0, pets=0)
        prices = self.prices | dict(child=18000, pet=5000, pet_ticket=10000)
        for level in LEVELS:
            p = plan | dict(level=level)
            r = calculate(p, prices, self.today)
            self.assertEqual(r, calculate(p, prices | dict(child=0, pet=0, pet_ticket=0), self.today))
            for count in (1, 2):
                family = calculate(p | dict(children=count, pets=count), prices, self.today)
                self.assertEqual(family["amounts"]["child"], 18000 * count)
                self.assertEqual(family["amounts"]["pet"], 5000 * count)
                self.assertEqual(family["amounts"]["pet_ticket"], 10000 * count)

    def test_incorrect_values(self):
        for change in (dict(adults=0), dict(children=-1), dict(pets=1.5), dict(months=13),
                       dict(months=0), dict(date=date(2025, 1, 1)), dict(date="2027"),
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

    @patch("requests.post")
    def test_ollama_numeric_answer(self, post):
        question = "Сколько отложить только на аренду за 5 месяцев?"
        self.assertEqual(lookup.topic(question), "plan")
        self.prices["rent"] = 37000
        data = ai.context(self.plan, self.result(), self.cities)
        self.assertEqual(data["Расходы в месяц после переезда"]["Аренда жилья"], 37000)
        answer = {"Ответ": "37 000 ₽ × 5 = 185 000 ₽", "Что проверить": "Повышение на 10%",
                  "Следующий шаг": "Уточнить цену на 5 месяцев"}
        post.return_value.json.return_value = {"message": {"content": json.dumps(answer)}}
        self.assertEqual(ai.analyze(data, question), answer)
        self.assertIn(question, post.call_args.kwargs["json"]["messages"][1]["content"])

    @patch("requests.post")
    def test_ollama_rejects_incomplete_answer(self, post):
        post.return_value.json.return_value = {"message": {"content": '{"Ответ":"185000"}'}}
        with self.assertRaises(RuntimeError):
            ai.analyze({}, "Сколько стоит аренда?")

    def test_ollama_offline(self):
        with patch("requests.get", side_effect=requests.ConnectionError):
            self.assertFalse(ai.status()[0])
        with patch("requests.post", side_effect=requests.Timeout), self.assertRaises(RuntimeError):
            ai.analyze(ai.context(self.plan, self.result(), self.cities))


class GuideTests(unittest.TestCase):
    def test_routes_and_prices(self):
        cities = load_cities()
        for start in cities:
            for dest in cities.keys() - {start}:
                p = dict(origin=start, destination=dest, adults=2, pets=0, children=0)
                rows = prep.services(p, cities)
                self.assertFalse(any(k in prep.PET_SERVICES for k, _, _ in rows))
                if start != "Нижний Новгород":
                    self.assertTrue(all(cost is None for _, _, cost in rows))
                tips = " ".join(title for title, _, _ in prep.guide(p, cities))
                self.assertNotIn("собакой", tips)
                self.assertEqual("Альберте" in tips, dest == "Калгари" and cities[start]["country"] != "Канада")
                abroad = cities[start]["country"] != cities[dest]["country"]
                self.assertEqual(prep.LANGUAGE in tips, abroad)
                self.assertNotIn("IELTS", tips)
                self.assertEqual("Экзамен по языку" in dict((k,n) for k,n,_ in rows), abroad)
                self.assertFalse(any(n for k,n,_ in rows if "экзамен" in k.lower()))

    def test_topics_and_sources(self):
        self.assertEqual(lookup.topic("Что нужно для переезда с котом?"), "pet")
        self.assertEqual(lookup.topic("Как перевозить скотч и документы?"), "docs")
        self.assertEqual(lookup.topic("Как перевезти собаку?"), "pet")
        self.assertEqual(lookup.topic("Сколько стоит перевезти кошку?"), "pet_cost")
        for question in (prep.LANGUAGE, "Нужно сдавать язык?", "Где сдать IELTS?", "Нужен ли PTE Core?"):
            self.assertEqual(lookup.topic(question), "language")
        self.assertEqual(lookup.topic("Какие документы перевести?"), "docs")
        p = dict(origin="Нижний Новгород", destination="Калгари", adults=1, pets=1, children=0)
        links = lookup.sources("language", prep.guide(p, load_cities(), prep.EXPRESS_ENTRY), [])
        self.assertEqual(links[0][1], prep.EXPRESS + "language-test.html")

    def test_purpose_and_exams(self):
        for country in ("Канада", "Грузия", "Сербия", "Казахстан", "Армения", "Россия"):
            for goal in prep.PURPOSES:
                _, text, task = prep.language_guide(country, goal)
                self.assertNotIn("IELTS", text)
                self.assertTrue(task)
        _, text, _ = prep.language_guide("Канада", prep.EXPRESS_ENTRY)
        self.assertIn("основному заявителю", text)
        self.assertEqual(len(prep.exam_centres(prep.EXPRESS_ENTRY)), 5)
        for exam in prep.CENTRES:
            self.assertIn(exam, text)
        self.assertNotIn("IELTS Academic", prep.exam_centres(prep.EXPRESS_ENTRY))
        self.assertNotIn("PTE Core", prep.exam_centres("Учёба"))
        self.assertIn("работодателя", prep.language_guide("Канада", "Работа")[1])
        self.assertIn("рабочий ВНЖ", prep.language_guide("Грузия", "Работа")[1])
        self.assertIn("факультета", prep.language_guide("Грузия", "Учёба")[1])

    @patch("lookup.requests.get")
    def test_site_lookup(self, get):
        site = ("Бюро", *lookup.PRICES["НН-Перевод"])
        page = get.return_value.__enter__.return_value
        page.status_code = 200
        page.iter_content.return_value = [
            ("<nav><svg></svg>Паспорт — меню</nav><script>Паспорт — 1</script>"
             "<b>Паспорт</b> — от 1200 руб.").encode()]
        self.assertNotIn("меню", lookup.search([site])[0][2])
        found = lookup.search([site])[0][2]
        self.assertIn("от 1200", found)
        self.assertNotIn("Паспорт — 1", found)
        self.assertFalse(get.call_args.kwargs["allow_redirects"])
        get.side_effect = requests.Timeout
        self.assertEqual(lookup.search([site])[0][2], "")


class InterfaceTests(unittest.TestCase):
    def setUp(self):
        import currency as fx
        rates = patch("currency.get_rates", return_value=(fx.BASE, "ЦБ РФ · " + fx.BASE_DATE))
        rates.start()
        self.addCleanup(rates.stop)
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
        a.segmented_control(key="level").select("Бережный").run()
        a.text_input(key="('Москва', 'Казань'):ticket").set_value("4500").run()
        self.visit("monitoring")
        self.assertEqual(len(a.get("plotly_chart")), 2)
        self.assertIn("9 000 ₽", "".join(h.value for h in a.get("html")))
        self.visit("route")
        self.assertEqual(a.session_state["plan"]["level"], "Бережный")
        self.assertEqual(a.text_input(key="saved").value, "123 456")
        self.click_label("Вернуть базовые цены")
        self.assertEqual(a.session_state["edits"][("Москва", "Казань")], {})

    def test_family_price_fields(self):
        a = self.app
        a.selectbox(key="destination").select("Белград").run()
        prefix = "('Москва', 'Белград'):"
        def shown(key):
            return any(field.key == prefix + key for field in a.text_input)

        self.assertFalse(any(shown(k) for k in ("child", "pet", "pet_ticket")))
        a.number_input(key="children").set_value(2).run()
        self.assertTrue(shown("child"))
        self.assertTrue(any("36 000 ₽" in c.value for c in a.caption))
        a.text_input(key=prefix + "child").set_value("12345").run()
        a.number_input(key="children").set_value(0).run()
        a.number_input(key="pets").set_value(2).run()
        self.assertFalse(shown("child"))
        self.assertTrue(shown("pet") and shown("pet_ticket"))
        self.visit("monitoring")
        html = "".join(el.value for el in a.get("html"))
        self.assertNotIn("расходы на детей", html.lower())
        self.assertIn("24 000 ₽", html)
        self.visit("route")
        a.number_input(key="pets").set_value(0).run()
        a.number_input(key="children").set_value(1).run()
        self.assertFalse(shown("pet") or shown("pet_ticket"))
        self.assertEqual(a.text_input(key=prefix + "child").value, "12 345")
        a.number_input(key="children").set_value(0).run()
        next(b for b in a.button if b.label == "Вернуть базовые цены").click().run()
        a.number_input(key="children").set_value(1).run()
        self.assertEqual(a.text_input(key=prefix + "child").value, "23 663,47")

    def test_monthly_balance_in_report(self):
        self.app.toggle(key="future_known").set_value(True).run()
        for income, amount in [(165000, "72 700 ₽"), (92300, "0 ₽"), (90000, "2 300 ₽")]:
            self.app.text_input(key="future").set_value(str(income)).run()
            self.visit("monitoring")
            label = "Свободно в месяц" if income >= 92300 else "Не хватает в месяц"
            self.assertIn(f"{label}<b>{amount}</b>", "".join(h.value for h in self.app.get("html")))
            self.visit("route")

    def click_label(self, label):
        next(b for b in self.app.button if b.label == label).click().run()
        self.assertFalse(self.app.exception)

    def test_tasks_and_notes(self):
        a = self.app
        self.visit("fact_check")
        a.text_input[0].set_value("  ")
        self.click_label("Добавить")
        self.assertTrue(a.warning)
        a.text_input[0].set_value("Передать ключи")
        self.click_label("Добавить")
        self.assertEqual(len(a.checkbox), 7)
        self.assertEqual(a.text_input[0].value, "")
        a.text_input[0].set_value(" передать КЛЮЧИ ")
        self.click_label("Добавить")
        self.assertTrue(a.warning)
        self.assertEqual(len(a.checkbox), 7)
        a.checkbox[-1].check().run()
        a.text_area[0].set_value("Адрес встречи\nвторой этаж").run()
        self.assertIn("1 из 7", a.get("progress")[0].text)
        self.click_label("Изменить")
        a.text_input[-1].set_value("Забрать ключи")
        self.click_label("Сохранить")
        self.assertEqual(a.checkbox[-1].label, "Забрать ключи")
        self.assertTrue(a.checkbox[-1].value)
        for city in ("Белград", "Казань"):
            self.visit("route")
            a.selectbox(key="destination").select(city).run()
            self.visit("fact_check")
            self.assertEqual("Забрать ключи" in [x.label for x in a.checkbox], city == "Казань")
            self.assertEqual(bool(a.text_area[0].value), city == "Казань")
        self.assertTrue(a.checkbox[-1].value)
        self.click_label("Удалить")
        self.click_label("Оставить")
        self.assertEqual(len(a.checkbox), 7)
        self.click_label("Удалить")
        self.click_label("Да, удалить")
        self.assertIn("0 из 6", a.get("progress")[0].text)
        self.assertIn("второй этаж", a.text_area[0].value)

    @patch("requests.get")
    @patch("requests.post")
    def test_question_and_task(self, post, get):
        get.return_value.json.return_value = {"models": [{"name": ai.MODEL}]}
        answer = {"Ответ": "Уточните состав платежей.", "Что проверить": "Возврат залога.",
                  "Следующий шаг": "Попросить образец договора"}
        post.return_value.json.return_value = {"message": {"content": json.dumps(answer)}}
        a = self.app
        self.visit("fact_check")
        a.text_area[0].set_value("Личная заметка").run()
        self.visit("auto_awesome")
        self.click_label("Проверить жильё")
        self.assertEqual(post.call_count, 1)
        self.assertIn("залог", post.call_args.kwargs["json"]["messages"][-1]["content"])
        a.text_area[0].set_value("Как проверить арендодателя?")
        self.click_label("Спросить ИИ")
        payload = post.call_args.kwargs["json"]
        question = payload["messages"][-1]["content"]
        self.assertIn("Как проверить арендодателя?", question)
        self.assertNotIn("Личная заметка", question)
        self.assertIn("Казань", question)
        self.click_label("Добавить в чек-лист")
        self.click_label("Добавить в чек-лист")
        self.assertTrue(a.info)
        self.click_label("Открыть чек-лист")
        self.assertEqual([x.label for x in a.checkbox].count(answer["Следующий шаг"]), 1)
        self.visit("route")
        a.number_input(key="pets").set_value(1).run()
        self.visit("auto_awesome")
        self.assertTrue(a.warning)
        self.assertFalse(any(b.label == "Добавить в чек-лист" for b in a.button))
        self.click_label("Проверить жильё")
        self.assertIn("питомц", post.call_args.kwargs["json"]["messages"][-1]["content"])
        self.assertEqual(post.call_count, 3)

    def start_trip(self, dest="Калгари"):
        self.app.selectbox(key="origin").select("Нижний Новгород").run()
        self.app.selectbox(key="destination").select(dest).run()
        self.app.number_input(key="pets").set_value(1).run()
        self.visit("auto_awesome")

    def html(self):
        return " ".join(h.value for h in self.app.get("html"))

    @patch("ai_assistant.status", return_value=(False, "Нет Ollama"))
    def test_preparation_budget(self, _):
        self.start_trip()
        a = self.app
        def set_value(label, value):
            next(field for field in a.number_input if field.label == label).set_value(value).run()

        self.assertIn("11 700 ₽", self.html())
        set_value("Количество · Чипирование", 0)
        self.assertIn("9 400 ₽", self.html())
        set_value("Количество · Нотариальное заверение", 4)
        self.assertIn("14 200 ₽", self.html())
        set_value("Количество · Анализ на антитела", 1)
        self.assertTrue(any("анализ на антитела" in w.value for w in a.warning))
        set_value("Цена за единицу, ₽ · Анализ на антитела", 7000)
        self.assertIn("21 200 ₽", self.html())
        self.visit("route")
        a.number_input(key="pets").set_value(0).run()
        self.visit("auto_awesome")
        self.assertIn("12 200 ₽", self.html())
        self.assertNotIn("Чипирование", self.html())
        self.assertFalse(any("питомца" in b.label for b in a.button))
        self.visit("route")
        a.selectbox(key="origin").select("Москва").run()
        self.visit("auto_awesome")
        self.assertNotIn("12 200 ₽", self.html())
        self.assertTrue(any("без цены" in w.value for w in a.warning))

    @patch("lookup.search")
    @patch("ai_assistant.status", return_value=(True, "Подключена"))
    @patch("ai_assistant.analyze")
    def test_one_click(self, analyze, _, search):
        self.start_trip()
        analyze.return_value = {"Ответ": "Уточните доплаты.", "Что проверить": "Вес переноски.",
                                "Следующий шаг": "Получить тариф перевозчика"}
        search.side_effect = lambda pages: [(name, url, "Тест") for name, url, _ in pages]
        self.click_label("Сколько стоит перевезти питомца?")
        self.assertEqual(analyze.call_count, 1)
        self.assertEqual(search.call_count, 1)
        self.assertIn("30 300 ₽", self.html())
        self.assertEqual(len(search.call_args.args[0]), 2)
        self.click_label("Добавить в чек-лист")
        self.assertEqual(analyze.call_count, 1)
        self.assertEqual(search.call_count, 1)
        self.app.toggle(key="search-web").set_value(False).run()
        self.app.selectbox[0].select(prep.EXPRESS_ENTRY).run()
        self.click_label(prep.LANGUAGE)
        self.assertEqual(search.call_count, 1)
        self.assertEqual(analyze.call_count, 2)
        self.assertIn("PTE Core", str(analyze.call_args.args[0]["Памятка"]))
        self.assertEqual(analyze.call_args.args[0]["Цель переезда"], prep.EXPRESS_ENTRY)
        self.app.selectbox[1].select("IELTS General Training").run()
        self.assertTrue(any("Ереван" in m.value for m in self.app.markdown))
        self.app.selectbox[1].select("TEF Canada").run()
        self.assertFalse(any("Ереван" in m.value for m in self.app.markdown))
        self.assertTrue(any("lefrancaisdesaffaires.fr" in m.value for m in self.app.markdown))
        self.assertEqual(analyze.call_count, 2)

    @patch("ai_assistant.status", return_value=(False, "Нет Ollama"))
    @patch("lookup.search")
    def test_language_goal_changes(self, search, _):
        a = self.app
        search.side_effect = lambda pages: [(name, url, "") for name, url, _ in pages]
        self.start_trip("Тбилиси")
        self.assertNotIn(prep.EXPRESS_ENTRY, a.selectbox[0].options)
        self.assertFalse(any("IELTS" in b.label for b in a.button))
        a.selectbox[0].select("Работа").run()
        self.click_label(prep.LANGUAGE)
        self.assertTrue(any("рабочий ВНЖ" in m.value for m in a.markdown))
        self.assertTrue(any("sda.gov.ge" in page[1] for page in search.call_args.args[0]))
        a.selectbox[0].select("Учёба").run()
        self.assertTrue(any("изменились" in w.value for w in a.warning))
        self.click_label(prep.LANGUAGE)
        self.assertTrue(any("tsu.ge" in m.value for m in a.markdown))
        self.visit("route")
        a.selectbox(key="destination").select("Калгари").run()
        self.visit("auto_awesome")
        self.assertEqual(a.selectbox[0].value, "Пока не знаю")
        self.assertIn(prep.EXPRESS_ENTRY, a.selectbox[0].options)
        self.visit("route")
        a.selectbox(key="destination").select("Казань").run()
        self.visit("auto_awesome")
        self.assertFalse(any(b.label == prep.LANGUAGE for b in a.button))
        self.assertFalse(any(box.label == "Цель переезда" for box in a.selectbox))

    @patch("ai_assistant.status", return_value=(False, "Нет Ollama"))
    @patch("lookup.search")
    def test_offline_guide(self, search, _):
        self.start_trip("Белград")
        search.side_effect = lambda pages: [(name, url, "") for name, url, _ in pages]
        self.click_label("Как перевезти питомца?")
        self.assertTrue(any("подтвердить не удалось" in c.value for c in self.app.caption))
        self.assertTrue(any("21 день" in c.value for c in self.app.markdown))
        self.click_label("Добавить задачу")
        self.visit("fact_check")
        self.assertTrue(any("регистрации в Сербии" in x.label for x in self.app.checkbox))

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
