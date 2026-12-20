"""Подключение только к локальному серверу Ollama."""

import json

import requests

from calculations import MONTHLY, ONCE, month_label


URL = "http://localhost:11434/api"
MODEL = "qwen2.5:3b"
SECTIONS = ["Ответ", "Что проверить", "Следующий шаг"]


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
    """Передаём в модель только заполненные поля и результаты активного режима."""
    def location(name):
        return f"{name}, {cities[name]['country']}"

    r = result
    if not r["gap"] and r["shortfall"]:
        readiness = "Сегодня бюджет собран, но к месяцу переезда денег не хватит"
    elif not r["gap"]:
        readiness = "Бюджет уже собран"
    elif not r["savings"]:
        readiness = "Взносов пока нет, срок накопления неизвестен"
    elif plan["date"] is None:
        readiness = "Срок рассчитывается по ежемесячному взносу, желаемый месяц не указан"
    elif r["shortfall"]:
        readiness = "При текущем темпе к выбранному месяцу не хватает средств"
    else:
        readiness = "Текущего темпа достаточно к сроку"
    data = {
        "Откуда": location(plan["origin"]), "Куда": location(plan["destination"]),
        "Сценарий расходов": plan["level"],
        "Взрослых": plan["adults"], "Детей": plan["children"], "Питомцев": plan["pets"],
        "Накоплено": plan["saved"],
        "Резерв в месяцах": plan["months"], "Резерв в рублях": r["reserve"],
        "Разовые расходы": {name: r["amounts"][k] for k, name in ONCE.items()},
        "Расходы в месяц после переезда": {name: r["amounts"][k] for k, name in MONTHLY.items()},
        "Всего в месяц после переезда": r["monthly"], "Всего разово": r["once"],
        "Цель с резервом": r["total"], "Готовность в процентах": r["ready"],
        "Не хватает до цели": r["gap"], "Взнос в месяц": r["savings"],
        "Месяцев до цели": r["wait"],
        "Месяц достижения цели": month_label(r["goal"]) if r["goal"] else "не определён",
        "Готовность": readiness,
    }
    if plan.get("contribution") is None:
        data["Доход сейчас"] = plan["income"]
        data["Расходы сейчас"] = plan["expenses"]
        data["Баланс сейчас в месяц"] = r["balance"]
    if plan["date"]:
        data["Месяц переезда"] = month_label(plan["date"])
        data["Нужный взнос в месяц"] = r["required"] if r["periods"] else "нет времени на взносы"
        data["Прогноз накоплений к переезду"] = r["at_move"]
        data["Нехватка к переезду"] = r["shortfall"]
        data["Успевают к сроку"] = "нет" if r["shortfall"] else "да"
    if r["free"] is None:
        data["Прогноз"] = "Будущий доход неизвестен. Не делай выводов об остатке или дефиците после переезда."
    else:
        data["Доход после переезда"] = plan["future"]
        data["Остаток в месяц после переезда"] = r["free"]
        data["Прогноз"] = ("Ежемесячный дефицит" if r["free"] < 0 else
                           "Доход равен расходам" if not r["free"] else "После переезда есть свободный остаток")
    return data


def suggested_questions(plan, r):
    """Предлагаем вопросы по текущему плану. Любой из них можно переписать."""
    if r["shortfall"]:
        risk = "К дате переезда денег не хватит. Как выбрать между переносом даты и сокращением расходов?"
    elif r["gap"] and not r["savings"]:
        risk = "На переезд не хватает денег, пока откладывать не получается. Что изменить в первую очередь?"
    elif r["free"] is None:
        risk = "Пока я не знаю будущий доход. Как оценить расходы и проверить, хватит ли резерва?"
    elif r["free"] < 0:
        risk = "После переезда расходы превысят доход. Что изменить до подписания договора?"
    elif not r["free"]:
        risk = "После переезда доход покроет только расходы. Как создать запас на непредвиденные траты?"
    else:
        risk = "Какие траты при заселении я мог упустить и как защитить резерв?"
    housing = "Что уточнить у арендодателя перед внесением залога?"
    if plan["pets"]:
        housing = "Как до оплаты залога убедиться, что в квартире разрешено жить с питомцами?"
    elif plan["children"]:
        housing = "Как проверить, что жильё и район подходят для переезда с детьми?"
    return {"Оценить риски": risk,
            "Найти экономию": "Какие расходы из моей сметы стоит сократить в первую очередь и как?",
            "Проверить жильё": housing}


def analyze(data, user_question="Что в плане переезда требует внимания в первую очередь?"):
    """Модель отвечает на конкретный вопрос, пользуясь расчётами Python."""
    instruction = (
        "Ты помощник по подготовке к переезду. Отвечай по-русски, на вы. "
        "Сначала прямо ответь на вопрос пользователя о его переезде с учётом анкеты. "
        "Не пересказывай финансовый отчёт. Не выдумывай факты, адреса, цены и законы. "
        "Не рассчитывай суммы. Не пиши цифры. Если данных мало, укажи, что уточнить. "
        "Информацию о документах, экзаменах и перевозке бери только из памятки. Учитывай цель переезда. "
        "Различай требования работодателя, вуза и миграционной программы. Не назначай экзамен по городу. "
        "Если ответа в памятке нет, "
        "предложи уточнить требования у компетентной службы. Смета подготовки показана отдельно. "
        "Не давай юридических советов. Резерв не является доходом. "
        "В поле «Ответ» дай конкретный совет с обоснованием в двух предложениях. "
        "В поле «Что проверить» укажи один риск или условие, от которого зависит решение. "
        "В поле «Следующий шаг» дай одну короткую выполнимую задачу для чек-листа. "
        "Начни её с глагола в неопределённой форме, не более 180 символов."
    )
    question = (f"Анкета и расчёты в рублях: {json.dumps(data, ensure_ascii=False)}\n"
                f"Вопрос о переезде: {user_question}\n"
                "Таблица с суммами уже показана пользователю. Дай только качественный совет "
                "без перечисления цен, сумм, дат и цифр.")
    schema = {"type": "object", "required": SECTIONS,
              "properties": {title: {"type": "string"} for title in SECTIONS}}
    schema["properties"]["Следующий шаг"]["maxLength"] = 180
    payload = {
        "model": MODEL, "stream": False, "format": schema,
        "messages": [{"role": "system", "content": instruction},
                     {"role": "user", "content": question}],
        "options": {"temperature": 0.15, "num_predict": 900, "num_ctx": 6144},
    }
    try:
        response = requests.post(f"{URL}/chat", json=payload, timeout=(3, 180))
        response.raise_for_status()
        answer = json.loads(response.json()["message"]["content"])
        if not all(isinstance(answer[k], str) and answer[k].strip() for k in SECTIONS):
            raise ValueError
        if len(answer["Следующий шаг"].strip()) > 180:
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
