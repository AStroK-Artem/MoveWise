"""Учебная модель бюджета. Расчёты выполняем в рублях после пересчёта местных цен."""

import json
from calendar import monthrange
from datetime import date
from decimal import Decimal
from pathlib import Path

import currency as fx


MONTHLY = {
    "rent": "Аренда жилья",
    "food": "Продукты",
    "transport": "Транспорт",
    "utilities": "Коммунальные услуги",
    "phone": "Интернет и связь",
    "household": "Бытовые расходы",
    "fun": "Развлечения",
    "child": "Дополнительные расходы на детей",
    "pet": "Содержание животных",
}
ONCE = {
    "ticket": "Билеты",
    "moving": "Перевозка вещей",
    "pet_ticket": "Перевозка животных",
    "documents": "Документы",
    "deposit": "Залог за жильё",
    "setup": "Обустройство жилья",
}
# В местной валюте платим за жизнь и обустройство. Дорога и документы заданы в рублях.
LOCAL = set(MONTHLY) | {"setup", "deposit", "child_food", "child_transport"}
PER_PERSON = ("food", "transport", "ticket", "documents")
# Проценты от базовой цены. Остальные статьи не зависят от сценария.
LEVELS = {
    "Бережный": {"rent": 80, "food": 85, "fun": 50, "household": 85, "setup": 70},
    "Базовый": {},
    "Расширенный": {"rent": 150, "food": 130, "fun": 180, "household": 125, "setup": 150},
}
FLEXIBLE = ("rent", "food", "household", "fun", "setup")
MONTH_NAMES = ("Январь", "Февраль", "Март", "Апрель", "Май", "Июнь",
               "Июль", "Август", "Сентябрь", "Октябрь", "Ноябрь", "Декабрь")
MAX_MONEY = 1_000_000_000


def month_label(value):
    return f"{MONTH_NAMES[value.month - 1]} {value.year}"


def rates_for(plan):
    if plan["level"] == "Свой":
        return plan["rates"]
    return LEVELS[plan["level"]]


def valid_amount(value):
    return type(value) is int and 0 <= value <= MAX_MONEY


def valid_price(price, local):
    if local and isinstance(price, Decimal):
        return price.is_finite() and 0 <= price <= MAX_MONEY and price.as_tuple().exponent >= -2
    return valid_amount(price)


def load_cities():
    """Проверяем структуру справочника до открытия анкеты."""
    data = json.loads(Path(__file__).with_name("cities.json").read_text(encoding="utf-8"), parse_float=Decimal)
    fields = (MONTHLY.keys() | ONCE.keys()) - {"deposit"}
    if not isinstance(data, dict) or len(data) < 3:
        raise ValueError("Для сравнения нужны минимум три города в cities.json.")
    for city, row in data.items():
        if (not isinstance(row, dict) or not isinstance(row.get("country"), str)
                or row["country"] not in fx.CODES or row.get("currency") != fx.CODES[row["country"]]
                or not all(valid_price(row.get(k), k in LOCAL and row["currency"] != "RUB")
                           for k in fields)):
            raise ValueError(f"Проверьте страну и цены в cities.json для города {city}.")
    return data


def add_months(start, months):
    """Для 31 января следующий взнос приходится на последний день февраля."""
    year, m = divmod(start.month - 1 + months, 12)
    year += start.year
    if year > 9999:
        return None
    day = min(start.day, monthrange(year, m + 1)[1])
    return date(year, m + 1, day)


def native_prices(cities, origin, destination):
    """Дорога по умолчанию оценена по двум условным тарифам из справочника."""
    if origin not in cities or destination not in cities or origin == destination:
        raise ValueError("Выберите два разных города из справочника.")
    source = cities[origin]
    prices = cities[destination].copy()
    prices.pop("currency")
    same_country = prices.pop("country") == source["country"]
    if same_country:
        prices["ticket"] = (prices["ticket"] + source["ticket"]) // 2
        if source["country"] != "Россия":
            prices["ticket"] //= 3
            prices["documents"] //= 5
    else:
        prices["ticket"] += source["ticket"]
    prices["deposit"] = prices["rent"]
    return prices


def prices_for(cities, origin, destination, quote=None, edits=None):
    """Держим цену в исходной валюте, переводим в рубли ровно один раз."""
    prices = native_prices(cities, origin, destination)
    code = cities[destination]["currency"]
    if quote is None:
        quote = fx.Quote(code, fx.BASE[code]) if code != "RUB" else fx.Quote()
    if quote.code != code:
        raise ValueError("Проверьте валюту города назначения.")
    prices.update(edits or {})
    return {key: quote.rubles(price) if key in LOCAL else price for key, price in prices.items()}


def price_units(plan):
    """Одни и те же количества для анкеты, вычислений и отчёта."""
    people = plan["adults"] + plan["children"]
    units = dict.fromkeys(PER_PERSON, people)
    units.update(child=plan["children"], pet=plan["pets"], pet_ticket=plan["pets"])
    return units


def calculate(plan, prices, today):
    """Считаем один маршрут. Сравнение использует ту же функцию, что и отчёт."""
    direct = plan.get("contribution") is not None
    amounts_to_check = [plan["saved"]]
    if direct:
        amounts_to_check.append(plan["contribution"])
    else:
        amounts_to_check.extend([plan["income"], plan["expenses"]])
    if plan["future"] is not None:
        amounts_to_check.append(plan["future"])
    if not all(valid_amount(n) for n in amounts_to_check):
        raise ValueError("Укажите целые суммы от 0 до 1 000 000 000 ₽.")
    for key, low, high in (("adults", 1, 20), ("children", 0, 20), ("pets", 0, 20),
                           ("months", 1, 12)):
        if type(plan[key]) is not int or not low <= plan[key] <= high:
            raise ValueError("Проверьте состав семьи и срок резерва.")
    deadline = plan["date"]
    periods = None
    if deadline is not None:
        if not isinstance(deadline, date):
            raise ValueError("Проверьте месяц переезда.")
        periods = (deadline.year - today.year) * 12 + deadline.month - today.month
        if periods < 0:
            raise ValueError("Выберите текущий или будущий месяц.")
    if plan["level"] not in LEVELS and plan["level"] != "Свой":
        raise ValueError("Выберите сценарий расходов.")
    if plan["level"] == "Свой" and not isinstance(plan.get("rates"), dict):
        raise ValueError("Настройте свой сценарий.")
    rates = rates_for(plan)
    for k, rate in rates.items():
        if k not in FLEXIBLE or type(rate) is not int or not 0 <= rate <= 250:
            raise ValueError("Проверьте настройки сценария.")

    # В каждой статье детская часть уже входит в сумму семьи.
    units = price_units(plan)
    amounts, kids = {}, {}
    for key in MONTHLY | ONCE:
        if not valid_amount(prices.get(key)):
            raise ValueError("Проверьте цены. Нужны целые неотрицательные суммы.")
        rate = rates.get("rent" if key == "deposit" else key, 100)
        unit_price = (prices[key] * rate + 50) // 100
        if key in PER_PERSON:
            child_price = prices.get("child_" + key, prices[key])
            if not valid_amount(child_price):
                raise ValueError("Проверьте детские тарифы.")
            kids[key] = ((child_price * rate + 50) // 100) * plan["children"]
            amounts[key] = unit_price * plan["adults"] + kids[key]
        else:
            amounts[key] = unit_price * units.get(key, 1)
    kids["child"] = amounts["child"]
    kids_monthly = kids["food"] + kids["transport"] + kids["child"]
    kids_once = kids["ticket"] + kids["documents"]

    monthly = sum(amounts[k] for k in MONTHLY)
    once = sum(amounts[k] for k in ONCE)
    # Первый месяц проживания уже входит в резерв. Залог возвращаемый, но нужен на старте.
    reserve = monthly * plan["months"]
    total = once + reserve
    if not total:
        raise ValueError("Бюджет равен нулю. Проверьте цены для маршрута.")
    gap = max(0, total - plan["saved"])
    balance = plan["contribution"] if direct else plan["income"] - plan["expenses"]
    savings = max(0, balance)
    wait = 0 if not gap else None
    if gap and savings:
        wait = (gap + savings - 1) // savings

    # Считаем по месяцам. Первый взнос приходится на следующий месяц.
    required = at_move = shortfall = None
    if periods is not None:
        required = (gap + periods - 1) // periods if periods else (None if gap else 0)
        at_move = plan["saved"] + periods * balance
        shortfall = max(0, total - at_move)
    free = None if plan["future"] is None else plan["future"] - monthly
    return dict(at_move=at_move, shortfall=shortfall, amounts=amounts, monthly=monthly,
                once=once, reserve=reserve, total=total, kids=kids, kids_monthly=kids_monthly,
                kids_once=kids_once, kids_total=kids_monthly * plan["months"] + kids_once,
                gap=gap, balance=balance, savings=savings, wait=wait, periods=periods,
                goal=add_months(today, wait) if wait is not None else None,
                required=required, free=free,
                ready=100 if not gap else plan["saved"] * 1000 // total / 10)


def checklist(plan, international):
    """Подбираем задачи по составу семьи, маршруту и планам по доходу."""
    tasks = [
        "Проверить документы всех участников и сделать копии",
        f"Найти жильё в городе {plan['destination']} и уточнить условия аренды",
        "Оценить варианты работы и дохода на новом месте" if plan["future"] is None else
        "Подтвердить работу и доход после переезда" if plan["future"] else
        "Начать поиск работы и обновить резюме",
        f"Подготовить резерв на {plan['months']} мес.",
        "Выбрать день и купить билеты" if plan["date"] else "Определить срок поездки и проверить билеты",
        "Составить опись вещей и договориться о перевозке",
    ]
    if plan["pets"]:
        tasks.append("Уточнить правила перевозки животных и согласовать их проживание")
    if plan["children"]:
        tasks.append("Выбрать школу или детский сад и подготовить документы детей")
    if international:
        tasks.extend(["Проверить условия въезда и пребывания на официальных ресурсах",
                      "Уточнить требования к переводам документов и страховке"])
    return tasks
