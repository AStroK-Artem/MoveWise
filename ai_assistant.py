"""Подключение только к локальному серверу Ollama."""

import json
import re

import requests

from calculations import MONTHLY, ONCE, month_label


URL = "http://localhost:11434/api"
MODEL = "qwen3:4b-instruct"
MODELS = (MODEL, "qwen2.5:3b")
SECTIONS = ["Ответ", "Что проверить", "Следующий шаг"]


def status(model=MODEL):
    """Проверяем отдельно доступность сервера и наличие модели."""
    try:
        response = requests.get(f"{URL}/tags", timeout=2)
        response.raise_for_status()
        names = [m["name"] for m in response.json()["models"]]
        if model not in names:
            return False, f"Модель не найдена. Выполните ollama pull {model}"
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


def analyze(data, user_question="Что в плане переезда требует внимания в первую очередь?",
            *, model=MODEL, custom=False):
    """Свободный вопрос требует только ответа. У быстрых советов есть ещё два поля."""
    instruction = (
        "Вы консультант по переезду. Сразу отвечайте на конкретный вопрос по-русски, "
        "естественно и кратко. Давайте содержательные советы без пересказа анкеты. "
        "Берите данные из анкеты, условия вопроса имеют приоритет. Явно отмечайте "
        "гипотетические сценарии и допущения. Не выдавайте неподтверждённые сведения за факты. "
        "Если для расчёта не хватает данных, задайте уточняющий вопрос. "
        "Вычисляйте самостоятельно. При любом финансовом расчёте обязательно укажите в поле "
        "«Ответ» итоговую сумму с валютой и формулу с исходными числами и результатом. "
        "Разделяйте тысячи пробелами. Указывайте период и учитывайте только нужные статьи. "
        "Различайте первоначальные расходы, новые расходы и экономию. "
        "Экономия = первоначальные расходы минус новые расходы за тот же период. "
        "При пересчёте сохраняйте неизменные статьи. В анкете общий бюджет переезда — это "
        "«Цель с резервом»: все разовые расходы плюс резерв на указанный срок. "
        "Не учитывайте одну статью дважды. Взнос в месяц — накопления до переезда. "
        "Для прогноза остатка нужен доход после переезда. Если он неизвестен, не судите о дефиците. "
        "Перед ответом перепроверьте арифметику и сверьте итог с суммой составляющих. "
        "В совете без запроса на расчёт предложите конкретные действия. Не назначайте новые цены "
        "и скидки самостоятельно даже в качестве примера. "
        "Документы, правила перевозки и экзамены объясняйте только по памятке для цели переезда. "
        "Не придумывайте цены, законы, ссылки или курсы. Не давайте юридических заключений. "
    )
    if custom:
        instruction += (
            "Пишите свободно в поле «Ответ». Для расчёта запишите полное равенство с валютой. "
            "За жильё берите строку «Аренда жилья» на всю семью за месяц и срок из вопроса. "
            "Залог и коммунальные услуги включайте только по запросу. Не путайте срок с резервом. "
            "Поле «Следующий шаг» можно пропустить. Оно нужно только для уместной задачи."
        )
    else:
        instruction += (
            "В «Ответ» дайте совет по вопросу с обоснованием. В «Что проверить» назовите один риск. "
            "В «Следующий шаг» предложите короткое действие для чек-листа с глаголом в начале."
        )
    question = (f"Анкета и расчёты в рублях: {json.dumps(data, ensure_ascii=False)}\n"
                f"Вопрос о переезде: {user_question}")
    if custom and re.search(r"жиль|аренд|квартир", user_question, re.I):
        rent = data.get("Расходы в месяц после переезда", {}).get("Аренда жилья")
        if rent is not None:
            question += f"\nАренда из анкеты за один месяц для всей семьи = {rent} ₽."
    fields = ["Ответ", "Следующий шаг"] if custom else SECTIONS
    required = ["Ответ"] if custom else SECTIONS
    schema = {"type": "object", "required": required,
              "properties": {title: {"type": "string"} for title in fields}}
    schema["properties"]["Следующий шаг"]["maxLength"] = 180
    payload = {
        "model": model, "stream": False, "format": schema,
        "messages": [{"role": "system", "content": instruction},
                     {"role": "user", "content": question}],
        "options": {"temperature": 0.1, "num_predict": 650, "num_ctx": 6144},
    }
    if model == MODEL:
        # У Qwen3 в общий лимит входят и рассуждения, и JSON с ответом.
        payload["options"]["num_predict"] = 3072
    # Повторяем один раз, если вместо вычисления пришло описание метода.
    math_request = custom and re.search(
        r"рассчита|посчита|вычисл|сколько.*(?:денег|аренд|жиль|рубл|отлож|накоп|месяц)",
        user_question, re.I | re.S)
    try:
        for attempt in range(2):
            response = requests.post(f"{URL}/chat", json=payload, timeout=(3, 180))
            response.raise_for_status()
            answer = json.loads(response.json()["message"]["content"])
            if not all(isinstance(answer[k], str) and answer[k].strip() for k in required):
                raise ValueError
            result = {k: answer[k].strip() for k in fields
                      if isinstance(answer.get(k), str) and answer[k].strip()}
            if len(result.get("Следующий шаг", "")) > 180:
                if not custom:
                    raise ValueError
                result.pop("Следующий шаг")
            text = result["Ответ"]
            if not math_request or re.search(r"=\s*[^\d\n]{0,8}\d", text) or text.rstrip().endswith("?"):
                return result
            if attempt == 0:
                payload["messages"].append({"role": "user", "content":
                    "Напишите конкретный расчёт цифрами в формате A × B = C с единицами. "
                    "Выберите нужный знак операции. Если данных мало, задайте вопрос."})
        result["Примечание"] = "Модель не показала полное равенство. Проверьте ответ по смете."
        return result
    except requests.Timeout as error:
        raise RuntimeError("Время ожидания истекло. Попробуйте другую модель.") from error
    except requests.RequestException as error:
        raise RuntimeError(f"Ошибка запроса. Проверьте Ollama и наличие модели {model}.") from error
    except (ValueError, KeyError, TypeError) as error:
        raise RuntimeError("Модель вернула неполный ответ. Запросите анализ ещё раз.") from error
