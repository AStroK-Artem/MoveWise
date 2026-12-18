"""Подключение только к локальному серверу Ollama."""

import json

import requests

from calculations import MONTHLY, ONCE


URL = "http://localhost:11434/api"
MODEL = "qwen2.5:3b"
SECTIONS = ["Готовность", "Риски", "Как сэкономить", "Подготовка", "Вывод"]


def status():
    """Проверяем отдельно доступность сервера и наличие модели."""
    try:
        response = requests.get(f"{URL}/tags", timeout=2)
        response.raise_for_status()
        names = [m["name"] for m in response.json()["models"]]
        if MODEL not in names:
            return False, f"Модель не найдена. Выполните ollama pull {MODEL}"
        return True, "Ollama подключена"
    except (requests.RequestException, ValueError, KeyError, TypeError):
        return False, "Нет связи с Ollama. Запустите приложение Ollama или команду ollama serve."


def context(plan, result, cities):
    """Модель получает готовые показатели и суммы, рассчитанные в Python."""
    def location(name):
        return f"{name}, {cities[name]['country']}"

    r = result
    if not r["gap"] and r["shortfall"]:
        readiness = "Сегодня бюджет собран, но к дате переезда из-за текущего дефицита денег не хватит"
    elif not r["gap"]:
        readiness = "Бюджет уже собран"
    elif not r["savings"]:
        readiness = "Бюджет не собран, свободных денег для взносов сейчас нет"
    elif r["wait"] <= r["periods"]:
        readiness = "Бюджет ещё не собран, текущего темпа достаточно к сроку"
    else:
        readiness = "Бюджет не собран, текущего темпа недостаточно к сроку"
    if r["free"] < 0:
        risk = "После переезда будет ежемесячный дефицит, доход ниже расходов"
    elif r["free"] == 0:
        risk = "После переезда доход равен расходам, нет свободного остатка"
    else:
        risk = "После переезда доход выше расходов, ежемесячный остаток положительный"
    return {
        "Откуда": location(plan["origin"]), "Куда": location(plan["destination"]),
        "Дата переезда": plan["date"].isoformat(), "Уровень жизни": plan["level"],
        "Взрослых": plan["adults"], "Детей": plan["children"], "Животных": plan["pets"],
        "Накоплено": plan["saved"], "Доход сейчас": plan["income"],
        "Расходы сейчас": plan["expenses"], "Доход после переезда": plan["future"],
        "Резерв в месяцах": plan["months"], "Резерв в рублях": r["reserve"],
        "Разовые расходы": {name: r["amounts"][k] for k, name in ONCE.items()},
        "Расходы в месяц после переезда": {name: r["amounts"][k] for k, name in MONTHLY.items()},
        "Всего в месяц после переезда": r["monthly"], "Всего разово": r["once"],
        "Цель с резервом": r["total"], "Готовность в процентах": r["ready"],
        "Не хватает до цели": r["gap"], "Баланс сейчас в месяц": r["balance"],
        "Возможный взнос в месяц": r["savings"], "Месяцев до цели": r["wait"],
        "Дата достижения цели": str(r["goal"]) if r["goal"] else "не определена",
        "Нужный взнос в месяц": r["required"] if r["periods"] else "до даты нет полных месяцев",
        "Прогноз баланса средств к дате переезда": r["at_move"],
        "Нехватка к дате переезда с учётом текущих расходов": r["shortfall"],
        "Успевают к сроку": "нет" if r["shortfall"] else "да",
        "Остаток в месяц после переезда": r["free"],
        "Готовность": readiness, "Прогноз": risk,
    }


def analyze(data):
    """Запрашиваем пять разделов в формате JSON. При ошибке не подменяем ответ."""
    instruction = (
        "Ты консультант по планированию переезда. Отвечай только по-русски, на вы. "
        "Жильё только арендуют. Запрещены расчёты и юридические советы. "
        "Не придумывай цены, доходы или обстоятельства. Не пиши числа и суммы в ответе: "
        "пользователь видит их в таблице. Используй выводы программы буквально."
    )
    family = f"маршрут {data['Откуда']} → {data['Куда']} и поиск арендного жилья"
    if data["Детей"]:
        family += ", переезд с детьми"
    if data["Животных"]:
        family += ", перевозку питомцев"
    # Самую крупную статью и приоритет выбирает программа, текст совета пишет модель.
    monthly = data["Расходы в месяц после переезда"]
    biggest = max(monthly, key=monthly.get)
    if data["Баланс сейчас в месяц"] < 0 and data["Успевают к сроку"] == "нет":
        priority = "как остановить расходование накоплений до переезда и пересмотреть бюджет"
    elif data["Остаток в месяц после переезда"] < 0:
        priority = "как устранить будущий дефицит до подписания договора аренды"
    elif data["Успевают к сроку"] == "нет":
        priority = "как пересмотреть срок или бюджет поездки"
    else:
        priority = "как сохранить финансовый резерв при переезде"
    question = (
        f"Анкета и расчёты в рублях: {json.dumps(data, ensure_ascii=False)}\n"
        "Напиши персональный анализ. В каждом разделе дай два содержательных предложения без цифр.\n"
        f"1. Готовность — поясни факт: {data['Готовность']}.\n"
        f"2. Риски — поясни прогноз: {data['Прогноз']}. Резерв не является доходом.\n"
        f"3. Как сэкономить — предложи конкретный способ сравнить цены по статье «{biggest}» "
        "без снижения качества жизни.\n"
        f"4. Подготовка — что сделать заранее, учитывая {family}.\n"
        f"5. Вывод — дай практический совет, {priority}."
    )
    schema = {"type": "object", "required": SECTIONS,
              "properties": {title: {"type": "string"} for title in SECTIONS}}
    payload = {
        "model": MODEL, "stream": False, "format": schema,
        "messages": [{"role": "system", "content": instruction},
                     {"role": "user", "content": question}],
        "options": {"temperature": 0.15, "num_predict": 900, "num_ctx": 4096},
    }
    try:
        response = requests.post(f"{URL}/chat", json=payload, timeout=(3, 180))
        response.raise_for_status()
        answer = json.loads(response.json()["message"]["content"])
        if not all(isinstance(answer[k], str) and answer[k].strip() for k in SECTIONS):
            raise ValueError
        if any(any(c.isdigit() for c in answer[k]) for k in SECTIONS):
            raise RuntimeError("В ответе есть непроверенные числа. Попробуйте запросить анализ ещё раз.")
        return {k: answer[k].strip() for k in SECTIONS}
    except requests.Timeout as error:
        raise RuntimeError("Время ожидания истекло. Повторите запрос к Ollama.") from error
    except requests.RequestException as error:
        raise RuntimeError("Ошибка запроса. Проверьте Ollama и наличие модели qwen2.5:3b.") from error
    except (ValueError, KeyError, TypeError) as error:
        raise RuntimeError("Модель вернула неполный ответ. Запросите анализ ещё раз.") from error
