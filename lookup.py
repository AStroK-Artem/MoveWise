"""Поиск по страницам из памятки. На сайты не отправляются вопрос и данные анкеты."""

import re
from concurrent.futures import ThreadPoolExecutor
from html.parser import HTMLParser

import requests

from preparation import LANGUAGE


# Ищем на языке источника. Никаких URL, введённых пользователем или моделью.
PRICES = {
    "НН-Перевод": ("https://nn-perevod.ru/price", r"Паспорт\s*[-–—]|Диплом\s*[-–—]"),
    "Зоосфера": ("https://zoosferavet.ru/terapiya/", r"Оформление ветеринарного паспорта"),
    "Азбука Вет": ("https://azbuka-vet.ru/uslugi-vak", r"Чипирование кошки|бешенства Рабикан"),
}
TERMS = {
    "pet": r"microchip|rabies vaccination certificate|vaccinated against rabies|ветеринарное свидетельство",
    "language": (r"approved language test|language requirements|english level certificate|"
                 r"admission requirements|work residence permit|job offer letter|residence permit|"
                 r"permanent residence|work permit|residency"),
    "licence": r"90 days|foreign driver.s licen[cs]e|exchange your driver.s licen[cs]e",
    "docs": r"ordinary passports|24 hours of|certified translation|english or french translation|work permit",
}


def topic(text):
    """Распознаём тему в готовом или собственном вопросе."""
    text = text.lower()
    pet = re.search(r"питом|собак|кошк|\bкот(?:а|у|ом|е|ы|ов)?\b|\bкот[её]н|щен|животн|ветерин|ветпаспорт|бешенств|чипир", text)
    cost = re.search("стоим|стои[тл]|сколько|бюджет|цен[аыу]|обойд|затрат|смет", text)
    if re.search("квартир|аренд|залог|жиль|продукт|питан|накоп|отлож|коммунал|зарплат", text):
        return "plan"
    if pet:
        duration = re.search("сколько (дн|недел|месяц|времени|час)", text)
        return "pet_cost" if cost and not duration else "pet"
    if re.search(r"ielts|ай[еэ]лт|язык|английск|французск|celpip|pte core|toefl|"
                 r"\b(tef|tcf)\b|экзамен.*(вуз|уч[ёе]б|работ)|express entry", text):
        return "language"
    if re.search(r"водител|\bправ(а|ами|ах|ам)?\b", text):
        return "licence"
    if cost:
        return "cost"
    if re.search("паспорт|перевод|диплом|регистрац|документ|виз[аыу]|въезд", text):
        return "docs"
    return "plan"


def matches(kind, title):
    if kind in ("pet", "pet_cost"):
        return "собакой" in title
    if kind == "language":
        return title == LANGUAGE
    if kind == "licence":
        return "Водительские" in title
    if kind == "docs":
        return any(word in title.lower() for word in ("паспорт", "документ", "въезд"))
    return False


def sources(kind, guides, price_names):
    if kind in ("cost", "pet_cost"):
        return [(name, *PRICES[name]) for name in price_names
                if kind == "cost" or name != "НН-Перевод"]
    pages = []
    for title, text, _ in guides:
        if matches(kind, title):
            for name, url in re.findall(r"\[([^]]+)\]\((https://[^)]+)\)", text):
                pages.append((name, url, TERMS[kind]))
    return pages[:3]


class PageText(HTMLParser):
    def __init__(self):
        super().__init__()
        self.parts = []
        self.hidden = 0

    def handle_starttag(self, tag, attrs):
        if tag in ("script", "style", "noscript", "svg", "nav"):
            self.hidden += 1

    def handle_endtag(self, tag):
        if tag in ("script", "style", "noscript", "svg", "nav"):
            self.hidden = max(0, self.hidden - 1)

    def handle_data(self, data):
        if not self.hidden:
            self.parts.append(data)


def find_text(page):
    name, url, pattern = page
    try:
        with requests.get(url, timeout=(2, 4), stream=True, allow_redirects=False) as response:
            if response.status_code != 200:
                return name, url, ""
            raw = bytearray()
            for chunk in response.iter_content(16384):
                raw.extend(chunk)
                if len(raw) >= 1_500_000:
                    break
            parser = PageText()
            parser.feed(raw.decode("utf-8", errors="replace"))
            text = " ".join(" ".join(parser.parts).split())
            match = re.search(pattern, text, re.I)
            if match:
                excerpt = text[max(match.start() - 35, 0):match.end() + 85]
                return name, url, " ".join(excerpt.split()[:23])
    except (requests.RequestException, ValueError, AssertionError):
        pass
    return name, url, ""


def search(pages):
    # Не блокируем ответ ожиданием каждой страницы по очереди.
    with ThreadPoolExecutor(max_workers=3) as pool:
        return list(pool.map(find_text, pages))
