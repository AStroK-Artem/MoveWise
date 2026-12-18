"""Учебная модель бюджета. Все цены и результаты храним в целых рублях."""

import json
from calendar import monthrange
from datetime import date
from pathlib import Path


MONTHLY = {
    "rent": "Аренда жилья",
    "food": "Продукты",
    "transport": "Транспорт",
    "utilities": "Коммунальные услуги",
    "phone": "Интернет и связь",
    "household": "Бытовые расходы",
    "fun": "Развлечения",
    "child": "Расходы на детей",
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
PER_PERSON = ("food", "transport", "ticket", "documents")
# Проценты от базовой цены. Остальные статьи не зависят от сценария.
LEVELS = {
    "Эконом": {"rent": 80, "food": 85, "fun": 50, "household": 85, "setup": 70},
    "Комфорт": {},
    "Премиум": {"rent": 150, "food": 130, "fun": 180, "household": 125, "setup": 150},
}
MAX_MONEY = 1_000_000_000


def valid_amount(value):
    return type(value) is int and 0 <= value <= MAX_MONEY


def load_cities():
    """Проверяем структуру справочника до открытия анкеты."""
    data = json.loads(Path(__file__).with_name("cities.json").read_text(encoding="utf-8"))
    fields = (MONTHLY.keys() | ONCE.keys()) - {"deposit"}
    if not isinstance(data, dict) or len(data) < 3:
        raise ValueError("Для сравнения нужны минимум три города в cities.json.")
    for city, row in data.items():
        if (not isinstance(row, dict) or not isinstance(row.get("country"), str)
                or not row["country"] or not all(valid_amount(row.get(k)) for k in fields)):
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


def prices_for(cities, origin, destination):
    """Дорога по умолчанию оценена по двум условным тарифам из справочника."""
    if origin not in cities or destination not in cities or origin == destination:
        raise ValueError("Выберите два разных города из справочника.")
    source = cities[origin]
    prices = cities[destination].copy()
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


def calculate(plan, prices, today):
    """Считаем один маршрут. Сравнение использует ту же функцию, что и отчёт."""
    for key in ("saved", "income", "expenses", "future"):
        if not valid_amount(plan[key]):
            raise ValueError("Укажите целые суммы от 0 до 1 000 000 000 ₽.")
    for key, low, high in (("adults", 1, 20), ("children", 0, 20), ("pets", 0, 20),
                           ("months", 1, 12)):
        if type(plan[key]) is not int or not low <= plan[key] <= high:
            raise ValueError("Проверьте состав семьи и срок резерва.")
    if not isinstance(plan["date"], date) or plan["date"] < today:
        raise ValueError("Выберите сегодняшнюю или будущую дату переезда.")
    if plan["level"] not in LEVELS:
        raise ValueError("Выберите уровень жизни.")

    people = plan["adults"] + plan["children"]
    units = dict.fromkeys(PER_PERSON, people)
    units.update(child=plan["children"], pet=plan["pets"], pet_ticket=plan["pets"])
    rates = LEVELS[plan["level"]]
    amounts = {}
    for key in MONTHLY | ONCE:
        if not valid_amount(prices.get(key)):
            raise ValueError("Проверьте цены. Нужны целые неотрицательные суммы.")
        rate = rates.get("rent" if key == "deposit" else key, 100)
        amounts[key] = (prices[key] * units.get(key, 1) * rate + 50) // 100

    monthly = sum(amounts[k] for k in MONTHLY)
    once = sum(amounts[k] for k in ONCE)
    # Первый месяц проживания уже входит в резерв. Залог возвращаемый, но нужен на старте.
    reserve = monthly * plan["months"]
    total = once + reserve
    if not total:
        raise ValueError("Бюджет равен нулю. Проверьте цены для маршрута.")
    gap = max(0, total - plan["saved"])
    balance = plan["income"] - plan["expenses"]
    savings = max(0, balance)
    wait = 0 if not gap else None
    if gap and savings:
        wait = (gap + savings - 1) // savings

    # Засчитываем только целые ежемесячные взносы до выбранной даты включительно.
    deadline = plan["date"]
    periods = (deadline.year - today.year) * 12 + deadline.month - today.month
    if add_months(today, periods) > deadline:
        periods -= 1
    required = (gap + periods - 1) // periods if periods else (None if gap else 0)
    # При дефиците текущие расходы уменьшают накопления даже после достижения цели.
    at_move = plan["saved"] + periods * balance
    shortfall = max(0, total - at_move)
    return dict(at_move=at_move, shortfall=shortfall, amounts=amounts, monthly=monthly, once=once, reserve=reserve, total=total,
                gap=gap, balance=balance, savings=savings, wait=wait, periods=periods,
                goal=add_months(today, wait) if wait is not None else None,
                required=required, free=plan["future"] - monthly,
                ready=100 if not gap else plan["saved"] * 1000 // total / 10)


def checklist(plan, international):
    """Подбираем задачи по составу семьи, маршруту и планам по доходу."""
    tasks = [
        "Проверить документы всех участников и сделать копии",
        f"Найти жильё в городе {plan['destination']} и уточнить условия аренды",
        "Подтвердить работу и доход после переезда" if plan["future"] else
        "Начать поиск работы и обновить резюме",
        f"Подготовить резерв на {plan['months']} мес.",
        "Купить билеты на выбранную дату",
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
