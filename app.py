"""MoveWise — локальное приложение для планирования переезда."""

from datetime import date, datetime
from html import escape
from decimal import Decimal
import re

import streamlit as st

import ai_assistant as ai
import currency as fx
import views as ui
import preparation as prep
import lookup
from calculations import (LEVELS, MONTHLY, ONCE, PER_PERSON, MONTH_NAMES, FLEXIBLE, add_months, calculate,
                          checklist, load_cities, price_units, prices_for, valid_amount, LOCAL, native_prices)


PAGES = {
    "Планирование переезда": "route",
    "Финансовый отчёт": "monitoring",
    "Сравнение городов": "location_city",
    "ИИ-помощник": "auto_awesome",
    "Чек-лист": "fact_check",
}
state = st.session_state


def navigate(page):
    state.page = page


def menu():
    with st.sidebar:
        st.html("""<div class="brand"><div>Move<b>Wise</b></div></div>
        <div class="eyebrow">МЕНЮ</div>""")
        for page, icon in PAGES.items():
            st.button(page, key=icon, icon=f":material/{icon}:", width="stretch",
                      type="primary" if state.page == page else "secondary",
                      on_click=navigate, args=(page,))
        st.html("""<div class="side-note"><strong>О ценах</strong>
            Базовые цены учебные. Для подготовки в Нижнем Новгороде есть примеры из местных прайсов.
            <br><br>Анкета, задачи и заметки доступны в текущем сеансе.</div>""")


def format_input(key):
    # При потере фокуса разделяем разряды и сохраняем ошибочный текст для исправления.
    raw = "".join(state[key].split())
    if raw.isdecimal() and len(raw) <= 10:
        state[key] = ui.digits(int(raw))


def money(label, value, key):
    raw = st.text_input(label, "" if value is None else ui.digits(value), key=key,
                        icon=":material/currency_ruble:", max_chars=24, placeholder="Введите сумму",
                        on_change=format_input, args=(key,))
    raw = "".join(raw.split())
    if not raw and (key == "future" or key.startswith("salary-")):
        return None
    if raw.isdecimal() and valid_amount(int(raw)):
        return int(raw)
    st.error("Введите целое число от 0 до 1 000 000 000 ₽.")
    state.invalid = True
    return value


def choose(label, choices, current, key, **options):
    choices = list(choices)
    index = choices.index(current) if current in choices else 0
    return st.selectbox(label, choices, index=index, key=key, **options)


def timing(p, today):
    mode = st.segmented_control("Срок переезда", ["Когда смогу переехать?", "Выбрать месяц и год"],
                                default="Выбрать месяц и год" if p["date"] else "Когда смогу переехать?",
                                key="timing", required=True, width="stretch")
    if mode == "Когда смогу переехать?":
        p["date"] = None
        return
    target = state.get("last_month", add_months(today, 6))
    year_col, month_col = st.columns(2)
    with year_col:
        year = choose("Год", range(today.year, today.year + 21), target.year, "target_year")
    with month_col:
        start = today.month if year == today.year else 1
        month = choose("Месяц", range(start, 13), max(start, target.month),
                       f"target_month-{year}", format_func=lambda i: MONTH_NAMES[i - 1])
    state.last_month = p["date"] = date(year, month, 1)
    st.caption("Проверим, хватит ли денег к концу выбранного месяца. Первый взнос — в следующем месяце.")
    if (year - today.year) * 12 + month - today.month >= 12:
        st.caption("Используем введённые цены без прогноза инфляции. Перед переездом обновите их.")


def quote_for(code):
    if code == "RUB":
        return fx.Quote()
    if code in state.manual_rates:
        return fx.Quote(code, state.manual_rates[code], "ручной курс")
    if state.get("checked_on") != date.today():
        state.fx_book = fx.get_rates()
        state.checked_on = date.today()
    rates, source = state.fx_book
    return fx.Quote(code, rates[code], source)


def format_decimal(key):
    text = "".join(state[key].split()).replace(",", ".")
    if re.fullmatch(r"[0-9]+(?:\.[0-9]{1,6})?", text):
        state[key] = fx.number(Decimal(text))


def decimal_field(label, value, key, *, rate=False, optional=False):
    """Местные суммы с точностью до сотых, курсы до шести знаков."""
    raw = st.text_input(label, "" if value is None else fx.number(value), key=key, max_chars=24,
                        placeholder="Введите сумму", on_change=format_decimal, args=(key,))
    text = "".join(raw.split()).replace(",", ".")
    if not text and optional:
        return None
    pattern = r"[0-9]+(?:\.[0-9]{1,6})?" if rate else r"[0-9]+(?:\.[0-9]{1,2})?"
    if re.fullmatch(pattern, text):
        amount = Decimal(text)
        if (rate and 0 < amount <= 100000) or (not rate and amount <= 1_000_000_000):
            return amount
    st.error("Введите положительный курс до 100 000 ₽ с точностью до 6 знаков." if rate else
             "Введите сумму от 0 до 1 000 000 000 с точностью до двух знаков.")
    state.invalid = True
    return value


def exchange_panel(code):
    if code == "RUB":
        return fx.Quote()
    manual = st.toggle("Задать курс вручную", value=code in state.manual_rates, key=f"manual-{code}")
    if manual:
        old = quote_for(code)
        rate = decimal_field(f"Сколько рублей за 1 {code}", old.rate, f"rate-input-{code}", rate=True)
        state.manual_rates[code] = rate
    else:
        state.manual_rates.pop(code, None)
    a, b = st.columns([2.5, 1], vertical_alignment="center")
    if not manual and b.button("Обновить курс", key="reload-fx", width="stretch"):
        state.pop("checked_on", None)
    q = quote_for(code)
    a.markdown(f"**1 {code} = {fx.number(q.rate)} ₽**  \n{q.source}")
    if not manual and not q.source.startswith("ЦБ РФ"):
        st.caption("Курс не обновился. Используем таблицу на указанную дату.")
    return q


def future_income(p, quote):
    if not st.toggle("Я знаю свой доход после переезда", key="future_known", persist_state="session"):
        p["foreign_salary"] = None
        return None
    code = quote.code
    if code != "RUB":
        code = st.segmented_control("Валюта будущего дохода", [code, "RUB"], default=code,
                                    key=f"salary-unit-{code}", required=True, persist_state="session")
    # Не переносим зарплату в другую страну с тем же числом и другой валютой.
    route = (p["origin"], p["destination"], code)
    amounts = state.setdefault("future_amounts", {})
    label = "Доход семьи после переезда в месяц"
    if code == "RUB":
        key = "future" if quote.code == "RUB" else f"salary-{route}"
        if key == "future" and state.get("rub_route") != route:
            state.pop("future", None)
            state.rub_route = route
        amount = money(label, amounts.get(route), key)
        if amount is not None and quote.code != "RUB":
            st.caption(quote.equivalent(amount))
    else:
        amount = decimal_field(f"{label}, {code}", amounts.get(route), f"salary-{route}", optional=True)
        if amount is not None:
            st.caption(f"≈ {ui.rub(quote.rubles(amount))} в месяц")
    amounts[route] = amount
    p["foreign_salary"] = amount if code != "RUB" else None
    return amount if p["foreign_salary"] is None else quote.rubles(amount)


def route_price(label, value, key, local, quote):
    if local and quote.code != "RUB":
        amount = decimal_field(f"{label}, {quote.code}", value, key)
        st.caption(f"≈ {ui.rub(quote.rubles(amount))}")
        return amount
    return money(label, value, key)


def finances(p, quote):
    with st.container(key="wallet"):
        ui.heading("Накопления и доход", "wallet")
        direct = "Знаю, сколько могу откладывать"
        mode = st.segmented_control("Как определить ежемесячный взнос?",
                                    [direct, "По доходам и расходам"],
                                    default=direct if p["contribution"] is not None else "По доходам и расходам",
                                    key="saving_mode", required=True, width="stretch", label_visibility="collapsed")
        a, b = st.columns(2)
        with a:
            p["saved"] = money("Уже накоплено", p["saved"], "saved")
        with b:
            p["months"] = choose("Финансовая подушка", range(1, 13), p["months"], "reserve",
                                 format_func=lambda n: f"{n} мес.", icon=":material/shield:")
        if mode == direct:
            state.last_sum = money("Могу откладывать в месяц", state.get("last_sum", 55000), "contribution")
            p["contribution"] = state.last_sum
        else:
            p["contribution"] = None
            a, b = st.columns(2)
            with a:
                p["income"] = money("Доход семьи сейчас в месяц", p["income"], "income")
            with b:
                p["expenses"] = money("Расходы семьи сейчас в месяц", p["expenses"], "expenses")
        p["future"] = future_income(p, quote)
        if p["future"] is None:
            st.caption("Будущий доход можно не указывать. В отчёте покажем, сколько нужно на жизнь в месяц.")


def scenario(p):
    with st.container(key="style"):
        ui.heading("Сценарий расходов", "sliders")
        p["level"] = st.segmented_control("Сценарий расходов", [*LEVELS, "Свой"], default=p["level"],
                                          key="level", required=True, width="stretch",
                                          label_visibility="collapsed")
        if p["level"] == "Свой":
            st.caption("Настройте каждую статью в процентах от базовой цены. Залог меняется вместе с арендой.")
            columns = st.columns(2)
            for i, key in enumerate(FLEXIBLE):
                label = "Аренда и залог" if key == "rent" else (MONTHLY | ONCE)[key]
                p["rates"][key] = columns[i % 2].slider(label, 0, 250, p["rates"][key],
                                                       step=5, format="%d%%", key=f"rate-{key}")
        else:
            description = {
                "Бережный": "Аренда и залог ниже на 20%, продукты и быт на 15%, досуг на 50%, обустройство на 30%.",
                "Базовый": "Цены из справочника с вашими правками. В режиме «Свой» можно отдельно настроить жильё, продукты, быт, досуг и обустройство.",
                "Расширенный": "Аренда, залог и обустройство выше на 50%, продукты на 30%, быт на 25%, досуг на 80%.",
            }
            st.caption(description[p["level"]])


def questionnaire(p, cities, today):
    with st.container(key="trip"):
        ui.heading("Маршрут и участники", "route")
        left, right = st.columns(2)
        with left:
            p["origin"] = choose("Откуда", cities, p["origin"], "origin", icon=":material/trip_origin:")
        with right:
            options = [c for c in cities if c != p["origin"]]
            p["destination"] = choose("Куда", options, p["destination"], "destination",
                                       icon=":material/location_on:")
        for column, key, label in zip(st.columns(3), ["adults", "children", "pets"],
                                      ["Взрослые", "Дети", "Питомцы"]):
            p[key] = column.number_input(label, int(key == "adults"), 20, p[key], key=key)
        quote = exchange_panel(cities[p["destination"]]["currency"])
        timing(p, today)
    finances(p, quote)
    scenario(p)
    edit_prices(cities, p, quote)


def reset_prices(route):
    state.edits.pop(route, None)
    for k in [*MONTHLY, *ONCE, "kids_rates", *("child_" + k for k in PER_PERSON)]:
        state.pop(f"{route}:{k}", None)


def edit_prices(cities, plan, quote):
    route = (plan["origin"], plan["destination"])
    units = price_units(plan)
    base = native_prices(cities, *route)
    prices = state.edits.get(route, {}).copy()
    with st.expander("Настроить цены маршрута", icon=":material/tune:"):
        if quote.code != "RUB":
            st.caption(f"Расходы на жизнь, залог и обустройство вводите в {quote.code}. "
                       "Билеты, перевозку и документы — в рублях. Пересчёт по курсу показан под ценой.")
        st.caption("Здесь указаны цены до применения сценария. Правки сохраняются для этого маршрута "
                   "до конца сеанса.")
        separate = False
        if plan["children"]:
            separate = st.toggle("Отдельные тарифы для детей", value="child_food" in prices,
                                 key=f"{route}:kids_rates")
            if not separate:
                for key in PER_PERSON:
                    prices.pop("child_" + key, None)
                st.caption("У взрослых и детей одинаковая цена на продукты, транспорт, билеты и документы. "
                           "Включите отдельные тарифы, чтобы учесть скидки или бесплатный проезд.")
        for title, group in [("В месяц", MONTHLY), ("Разово", ONCE)]:
            st.markdown(f"**{title}**")
            visible = [key for key in group if units.get(key, 1)]
            for i, key in enumerate(visible):
                label = group[key]
                if i % 2 == 0:
                    columns = st.columns(2)
                if key in PER_PERSON:
                    label += " на взрослого" if separate else " на человека"
                elif key == "child":
                    label = "Прочее на ребёнка (сад, кружки, одежда)"
                elif key == "pet":
                    label = "Содержание одного питомца"
                elif key == "pet_ticket":
                    label = "Перевозка одного питомца"
                with columns[i % 2]:
                    amount = route_price(label, prices.get(key, base[key]), f"{route}:{key}",
                                         key in LOCAL, quote)
                    if amount != base[key]:
                        prices[key] = amount
                    else:
                        prices.pop(key, None)
                    if key in PER_PERSON and separate:
                        child_key = "child_" + key
                        prices[child_key] = route_price(group[key] + " на ребёнка", prices.get(child_key, amount),
                                                        f"{route}:{child_key}", key in LOCAL, quote)
                    unit = quote.rubles(amount) if key in LOCAL else amount
                    if key in PER_PERSON and plan["children"]:
                        child = prices.get("child_" + key, amount)
                        adult_sum = plan["adults"] * unit
                        child_sum = plan["children"] * (quote.rubles(child) if key in LOCAL else child)
                        st.caption(f"Взрослые {ui.rub(adult_sum)} + дети {ui.rub(child_sum)} "
                                   f"= **{ui.rub(adult_sum + child_sum)}** до поправок")
                    elif key in ("child", "pet", "pet_ticket"):
                        period = "разово" if key == "pet_ticket" else "в месяц"
                        st.caption(f"{units[key]} × {ui.rub(unit)} = **{ui.rub(units[key] * unit)}** {period}")
        state.edits[route] = prices
        st.button("Вернуть базовые цены", on_click=reset_prices, args=(route,))


def result_for(p, destination, cities, today):
    route = p["origin"], destination
    quote = quote_for(cities[destination]["currency"])
    if destination == p["destination"] and p.get("foreign_salary") is not None:
        p["future"] = quote.rubles(p["foreign_salary"])
    prices = prices_for(cities, *route, quote, state.edits.get(route))
    result = calculate(p, prices, today)
    result["quote"] = quote
    return result


def compare(p, cities, today):
    with st.container(key="compare"):
        ui.heading("Направления", "route")
        options = [c for c in cities if c != p["origin"]]
        default = list(dict.fromkeys([p["destination"], "Санкт-Петербург", "Екатеринбург", *options]))
        selected = state.get("selection", [c for c in default if c in options][:3])
        selected = st.multiselect("Выберите от 2 до 5 городов", options, [c for c in selected if c in options],
                                  max_selections=5, placeholder="Добавьте города", key="directions")
        state.selection = selected
        if not 2 <= len(selected) <= 5:
            st.info("Добавьте ещё одно направление для сравнения." if selected else
                    "Выберите хотя бы два города.")
            return
        ui.comparison({c: result_for(p, c, cities, today) for c in selected})


def task_list(plan, cities):
    route = plan["origin"], plan["destination"]
    international = cities[route[0]]["country"] != cities[route[1]]["country"]
    personal = state.setdefault("personal_tasks", {}).setdefault(route, {})
    state.setdefault("next_task", 0)
    return route, checklist(plan, international), personal


def save_task(title, personal, suggested, task_id=None):
    """Общая проверка ручных задач и предложений ИИ."""
    title = " ".join(title.split())
    existing = suggested + [v for k, v in personal.items() if k != task_id]
    if not title:
        return "Введите текст задачи."
    if title.casefold() in {v.casefold() for v in existing}:
        return "Такая задача уже есть в списке."
    if task_id is None:
        state.next_task += 1
        task_id = state.next_task
    personal[task_id] = title
    return None


def estimate(plan, cities, route):
    """Доступные цены зависят от города выезда. Количество можно менять независимо от цены."""
    selected, missing = [], []
    with st.expander("Изменить услуги и цены", icon=":material/tune:"):
        st.caption("Поставьте 0 в количестве, чтобы убрать услугу. Для добавления укажите количество и цену. "
                   "Если услуга уже входит в другую, учитывайте её только один раз.")
        for col, header in zip(st.columns([3, 1.5, 2, 1.5]), ["Услуга", "Кол-во", "Цена, ₽", "Сумма"]):
            col.caption(header)
        for label, amount, price in prep.services(plan, cities):
            key = f"{route}-{label}"
            name, count, value, total = st.columns([3, 1.5, 2, 1.5], vertical_alignment="center")
            name.write(label)
            qty = count.number_input(f"Количество · {label}", 0, 100, amount, key=f"qty-{key}-{amount}",
                                     label_visibility="collapsed", persist_state="session")
            unit = value.number_input(f"Цена за единицу, ₽ · {label}", 0, 1_000_000_000, price,
                                      key=f"price-{key}", step=100, placeholder="Цена, ₽",
                                      label_visibility="collapsed", persist_state="session")
            if qty and unit is None:
                missing.append(label)
            if qty and unit is not None:
                selected.append((label, qty, unit))
            amount_text = "Уточнить" if unit is None else ui.rub(qty * unit)
            total.write(amount_text if qty else "—")
    return selected, missing


def preparation(p, r, cities, route, personal, suggested, goal):
    topics = prep.guide(p, cities, goal)
    foreign = cities[route[0]]["country"] != cities[route[1]]["country"]
    left, right = st.columns([1.08, 1])
    with left, st.container(key="guide"):
        ui.heading("Что подготовить", "list")
        st.caption(("Пример для граждан РФ. Уточните требования по цели поездки. " if foreign else "")
                   + f"Проверено {prep.CHECKED}.")
        for title, text, task in topics:
            with st.expander(title):
                st.markdown(text)
                if task in personal.values():
                    st.caption("Уже в вашем чек-листе")
                elif st.button("Добавить задачу", key=f"add-{route}-{title}", help=task,
                               icon=":material/add_task:"):
                    warning = save_task(task, personal, suggested)
                    if warning:
                        st.info(warning)
                    else:
                        st.success("Добавлено в чек-лист. " + task)
    # Таблица наверху обновляется по полям в полноширинном блоке под ней.
    with right, st.container(key="quote"):
        ui.heading(f"Подготовка · {route[0]}", "wallet")
        local = route[0] == prep.HOME and (foreign or p["pets"])
        if local:
            st.caption(f"Пример набора услуг по прайсам на {prep.CHECKED}. Выберите нужное ниже.")
        else:
            st.caption("Для этого маршрута нет готовых тарифов. Введите цены города выезда в рублях ниже.")
        totals = st.container()
    selected, missing = estimate(p, cities, route)
    amount = sum(qty * price for _, qty, price in selected)
    with totals:
        if selected:
            st.html(f'<div class="quote-total">{ui.rub(amount)}</div>')
            if r["quote"].code != "RUB":
                st.caption(r["quote"].equivalent(amount) + " · цены подготовки вводятся в рублях")
            st.caption("По заполненным строкам" if missing else "За выбранные услуги")
            rows = [(label, f"{qty} × {ui.digits(price)}", ui.rub(qty * price))
                    for label, qty, price in selected]
            ui.table(["Услуга", "Кол-во × ₽", "Сумма"], rows)
            docs = r["amounts"]["documents"]
            st.caption(f"В отчёте на документы заложено {ui.rub(docs)}. "
                       "Смета показана отдельно, чтобы избежать двойного учёта.")
            if not missing:
                st.markdown(f"Если эта смета полностью заменяет статью «Документы», "
                            f"примерный бюджет с резервом составит **{ui.dual(r['total'] - docs + amount, r)}**.")
        elif not missing:
            st.caption("Услуги пока не выбраны.")
        if missing:
            st.warning("В итог не входят услуги без цены — " + ", ".join(missing).lower() + ".")
        sources = []
        if local and foreign:
            sources.append("НН-Перевод")
        if local and p["pets"]:
            sources.extend(["Зоосфера", "Азбука Вет"])
        if sources:
            st.caption(" · ".join(f"[{name}]({lookup.PRICES[name][0]})" for name in sources))
    if foreign:
        st.caption("До оплаты уточните, где примут перевод, на какой язык и с каким заверением. "
                   "Пошлины, анализы, экзамены и поездки учитываются только при выборе и вводе цен.")
    if foreign and p["pets"] and cities[route[0]]["country"] == "Россия":
        st.caption(f"[Оформление ветеринарных сопроводительных документов в РФ]({prep.VET_LAW}) "
                   "бесплатно. Ветпаспорт, приём и исследования могут оплачиваться отдельно. "
                   "Перевозка учитывается в финансовом отчёте.")
    return topics, sources, {name: n * cost for name, n, cost in selected}, missing


def quick_questions(p, r, cities):
    """Каждая кнопка запускает вопрос сразу. Для своей формулировки есть отдельное поле."""
    foreign = cities[p["origin"]]["country"] != cities[p["destination"]]["country"]
    questions = {}
    if p["pets"]:
        questions["Как перевезти питомца?"] = (
            "Как перевезти питомца вместе с хозяином и с чего начать? Вид питомца пока не указан.")
        questions["Сколько стоит перевезти питомца?"] = (
            "Сколько стоит подготовить и перевезти всех питомцев из анкеты? Что ещё проверить в смете?")
    if foreign:
        questions["Какие документы нужны?"] = "Какие документы подготовить до выезда? С чего начать?"
    questions["Сколько стоит подготовка?"] = "Сколько стоит подготовка по моей смете? Что ещё уточнить?"
    if foreign:
        questions[prep.LANGUAGE] = "Нужен ли языковой экзамен для моей цели и где его можно сдать?"
    if foreign and cities[p["destination"]]["country"] in ("Канада", "Сербия"):
        questions["Что делать с правами?"] = "Что уточнить про водительские права перед переездом?"
    return dict(list((questions | ai.suggested_questions(p, r)).items())[:6])


def calculations_for_question(kind, costs, missing, r):
    """Модель объясняет результат, суммы считаются здесь."""
    if kind == "pet_cost":
        lines = {k: v for k, v in costs.items() if k in prep.PET_SERVICES}
        lines["Перевозка из анкеты"] = r["amounts"]["pet_ticket"]
        unknown = [k for k in missing if k in prep.PET_SERVICES]
    elif kind == "cost":
        lines, unknown = costs, missing
    else:
        return
    if lines:
        rows = [(name, ui.rub(cost)) for name, cost in lines.items()]
        rows.append(("Итого по указанным ценам", ui.dual(sum(lines.values()), r)))
        ui.table(["Расходы", "Сумма"], rows, ["Итого по указанным ценам"])
    else:
        st.caption("Укажите цены и количество в разделе «Изменить услуги и цены».")
    if unknown:
        st.warning("Нужны цены на следующие услуги — " + ", ".join(unknown).lower() + ".")
    if kind == "pet_cost":
        st.caption("Перевозка уже входит в финансовый отчёт. По умолчанию это учебная цена. "
                   "Уточните тариф по весу с переноской, размерам и всем пересадкам. "
                   "Учитываются только выбранные ветеринарные услуги и перевозка.")


def show_sources(result):
    if not result["pages"]:
        if result["web"] and result["kind"] != "plan":
            st.caption("По этой теме для маршрута пока нет сайтов для поиска. Использованы локальные данные.")
        return
    if not result["web"]:
        st.caption("Поиск на сайтах выключен. Использована сохранённая памятка.")
        return
    hits = result["hits"]
    count = sum(bool(snippet) for _, _, snippet in hits)
    if count:
        label = f"Совпадения на сайтах — {count} из {len(hits)} · {result['time']}"
    else:
        st.caption("В интернете ничего подтвердить не удалось. Показаны сохранённые сведения.")
        label = "Проверить источники вручную"
    with st.expander(label, expanded=bool(count)):
        st.caption("Фрагменты страниц на языке источника. Сравните их с памяткой, "
                   "цены и правила автоматически не заменяются.")
        for name, url, snippet in hits:
            st.markdown(f"[{name}]({url})")
            st.text("…" + snippet + "…" if snippet else "Страница недоступна или совпадений нет.")


def show_exam_centres(goal, route):
    options = prep.exam_centres(goal)
    exam = st.selectbox("Где сдать экзамен", list(options), index=None, key=f"exam-{route}-{goal}",
                        placeholder="Выберите тест, который у вас запросили")
    if not exam:
        st.caption("Проверьте, какой тест принимает ваша программа. Выбор центра не меняет смету.")
        return
    st.markdown(f"[{exam} · Найти центр и дату на сайте организатора]({options[exam]})")
    if exam == "IELTS General Training":
        st.markdown(prep.IELTS_EXAMPLES)
        st.caption(f"Прайсы проверены {prep.CHECKED}.")
    st.caption("Подтвердите возможность записи для нерезидента с вашим паспортом, "
               "свободные даты и цену. Расходы на тест и поездку можно внести в смету в рублях.")


def assistant(p, r, cities):
    route, suggested, personal = task_list(p, cities)
    # Сначала собираем цены, но поле вопросов показываем в самом верху.
    panel = st.container(key="analysis")
    country = cities[route[1]]["country"]
    goal = None
    with panel:
        ui.heading("Частые вопросы", "spark")
        if cities[route[0]]["country"] != country:
            choices = prep.PURPOSES + ([prep.EXPRESS_ENTRY] if country == "Канада" else [])
            goal = st.selectbox("Цель переезда", choices, key=f"purpose-{route}", persist_state="session")
    topics, sources, costs, missing = preparation(p, r, cities, route, personal, suggested, goal)
    data = ai.context(p, r, cities)
    if r["quote"].code != "RUB":
        data["Курс для справки, все суммы анкеты уже в рублях"] = r["quote"].label()
    if goal:
        data["Цель переезда"] = goal
    data["Отдельная смета подготовки, рубли"] = costs
    data["Выбранные услуги без цены"] = missing
    answers = state.setdefault("answers", {})
    with panel:
        model = st.radio("Модель Ollama", ai.MODELS, horizontal=True, key="qwen-model", persist_state="session")
        online, message = ai.status(model)
        if online:
            st.badge(f"{message} · {model}", color="green")
        else:
            st.warning(message + " Памятка, поиск и смета доступны без ИИ.")
            st.button("Проверить подключение")
        web = st.toggle("Искать на сайтах из памятки и в прайсах", value=True, key="search-web",
                        persist_state="session")
        st.caption("Нажмите на вопрос для ответа. На внешние сайты отправляется только запрос страницы. "
                   "Анкета и ваш вопрос остаются на компьютере.")
        custom = False
        prompt = ""
        questions = quick_questions(p, r, cities)
        per_row = 2 if len(questions) == 4 else 3
        for i, (label, question) in enumerate(questions.items()):
            if i % per_row == 0:
                columns = st.columns(min(per_row, len(questions) - i))
            if columns[i % per_row].button(label, width="stretch"):
                prompt = question
        if goal is None:
            with st.expander(prep.LANGUAGE):
                st.write("Вы выбрали переезд внутри одной страны. Для проверки языковых требований "
                         "при переезде за границу выберите город в другой стране в разделе «Планирование "
                         "переезда». Затем здесь появятся выбор цели и кнопка про экзамен.")
        with st.expander("Задать свой вопрос"):
            with st.form(f"ask-{route}", border=False):
                text = st.text_area("Ваш вопрос", key=f"question-{route}", height=100, max_chars=800,
                                    placeholder="Какие справки нужны для кошки?",
                                    persist_state="session").strip()
                if st.form_submit_button("Спросить ИИ", type="primary"):
                    if text:
                        custom = True
                        prompt = text
                    else:
                        st.warning("Введите вопрос.")
        if prompt:
            kind = lookup.topic(prompt)
            pages = lookup.sources(kind, topics, sources)
            answers[route] = dict(data=data, model=model, question=prompt, kind=kind, pages=pages, web=web,
                                  hits=[], time="", advice=None, error="")
        if route not in answers:
            return
        result = answers[route]
        if result.get("model") != model:
            st.info("Модель изменилась. Задайте вопрос ещё раз.")
            return
        if result["data"] != data:
            st.warning("План или цель изменились. Нажмите на вопрос ещё раз для нового ответа.")
            return
        kind = result["kind"]
        st.html(f'<div class="advice"><strong>{escape(result["question"])}</strong></div>')
        if kind in ("pet", "pet_cost") and not p["pets"]:
            st.info("Укажите питомца в разделе «Планирование переезда», чтобы увидеть условия и расходы.")
            return
        calculations_for_question(kind, costs, missing, r)
        matches = {title: text for title, text, _ in topics if lookup.matches(kind, title)}
        if kind in ("pet", "docs", "licence", "language"):
            if matches:
                for text in matches.values():
                    st.markdown(text)
                st.caption(f"Сохранённая памятка от {prep.CHECKED}. Сверьте правила на дату выезда.")
                if kind == "language":
                    show_exam_centres(goal, route)
            else:
                st.caption("Для этого вопроса по маршруту нет подробной памятки. Проверьте условия у получателя.")
        if prompt and web and result["pages"]:
            with st.spinner("Ищу совпадения на сайтах…"):
                result["hits"] = lookup.search(result["pages"])
                result["time"] = datetime.now().strftime("%d.%m.%Y %H:%M")
        show_sources(result)
        if prompt and online:
            # Страницы показываем отдельно. В модель не передаём сырой HTML и материалы из сети.
            context = data | {"Памятка": {k: re.sub(r"\[([^]]+)\]\([^)]+\)", r"\1", v)
                                          for k, v in matches.items()}}
            if kind == "language" and matches:
                context["Выбор центра"] = "Ссылку на центр даёт поле «Где сдать экзамен». Не выдумывай адресов."
            with st.spinner("Qwen готовит рекомендации…"):
                try:
                    result["advice"] = ai.analyze(context, prompt, model=model, custom=custom)
                except RuntimeError as error:
                    result["error"] = str(error)
        if result["error"]:
            st.warning(result["error"])
        answer = result["advice"]
        if not answer:
            if not prompt and online and not result["error"]:
                st.caption("Нажмите на вопрос ещё раз, чтобы получить ответ от Qwen.")
            elif not online and kind == "plan":
                st.caption("Для ответа на этот вопрос запустите Ollama и нажмите на вопрос ещё раз.")
            return
        st.caption("Ответ Qwen. Модель может ошибаться. Сверьте расчёт с финансовым отчётом.")
        for title, paragraph in answer.items():
            st.html(f'<div class="advice"><strong>{title}</strong>{escape(paragraph).replace(chr(10), "<br>")}</div>')
        if not answer.get("Следующий шаг"):
            return
        add, show = st.columns(2)
        if add.button("Добавить в чек-лист", icon=":material/add_task:", key="save-advice"):
            warning = save_task(answer["Следующий шаг"], personal, suggested)
            if warning:
                st.info(warning)
            else:
                st.success("Задача добавлена в чек-лист этого маршрута.")
        show.button("Открыть чек-лист", on_click=navigate, args=("Чек-лист",))


def task_form(route, personal, suggested, task_id=None):
    """Форма добавления и переименования. При правке галочка остаётся у той же задачи."""
    editing = task_id is not None
    tag = task_id if editing else f"new-{state.next_task}"
    key = f"task-form-{route}-{tag}"
    with st.form(key, border=False):
        entry, action = st.columns([4, 1], vertical_alignment="center")
        text = entry.text_input("Текст задачи", value=personal.get(task_id, ""),
                                placeholder="Например, договориться о передаче ключей",
                                max_chars=180, label_visibility="collapsed", key=key+"-text")
        with action:
            submit = st.form_submit_button("Сохранить" if editing else "Добавить",
                                           type="primary", width="stretch", key=key+"-ok")
        if editing and st.form_submit_button("Отмена", type="tertiary", key=key+"-cancel"):
            state.task_action = None
            st.rerun()
    if submit:
        warning = save_task(text, personal, suggested, task_id)
        if warning:
            st.warning(warning)
        else:
            state.task_action = None
            st.rerun()


def tasks(p, cities):
    route, items, personal = task_list(p, cities)
    state.setdefault("task_action", None)
    completed = state.done.setdefault(route, set())
    with st.container(key="tasks"):
        ui.heading("Подготовка к переезду", "list")
        progress = st.empty()
        for item in items:
            if st.checkbox(item, item in completed, key=f"{route}-{item}"):
                completed.add(item)
            else:
                completed.discard(item)

        st.markdown("**Мои задачи**")
        # После добавления новый ключ очищает строку ввода.
        task_form(route, personal, items)
        for task_id, title in personal.items():
            row, edit, remove = st.columns([6, 1.6, 1.5], vertical_alignment="center")
            # Пользовательский текст показываем буквально, без разметки Markdown.
            label = re.sub(r"([\\`*_{}\[\]()<>#!|~$])", r"\\\1", title)
            if row.checkbox(label, task_id in completed, key=f"done-{task_id}"):
                completed.add(task_id)
            else:
                completed.discard(task_id)
            if edit.button("Изменить", icon=":material/edit:", key=f"edit-{task_id}", type="tertiary"):
                state.task_action = ("edit", task_id)
            if remove.button("Удалить", icon=":material/delete:", key=f"delete-{task_id}", type="tertiary"):
                state.task_action = ("delete", task_id)
            if state.task_action == ("edit", task_id):
                task_form(route, personal, items, task_id)
            elif state.task_action == ("delete", task_id):
                st.caption("Удалить эту задачу из чек-листа?")
                yes, no = st.columns(2)
                if yes.button("Да, удалить", key=f"confirm-{task_id}"):
                    del personal[task_id]
                    completed.discard(task_id)
                    state.task_action = None
                    st.rerun()
                if no.button("Оставить", key=f"keep-{task_id}"):
                    state.task_action = None
                    st.rerun()

        # Считаем только задачи, которые относятся к текущему плану.
        visible = {item: item for item in items} | personal
        count = len(completed.intersection(visible))
        total = len(visible)
        progress.progress(count / total, text=f"Выполнено {count} из {total} · {count / total:.0%}")

    with st.container(key="notes"):
        notes = st.text_area("Заметки к маршруту", key=f"notes-{route}", persist_state="session",
                             placeholder="Контакты, адреса, условия аренды и другие детали…",
                             height=120, max_chars=5000)
        st.caption("Заметки не влияют на прогресс. Скачайте список до обновления страницы, "
                   "чтобы сохранить задачи, отметки и заметки.")
        lines = [f"MoveWise · {route[0]} → {route[1]}", f"Выполнено {count} из {total}", ""]
        for key, title in visible.items():
            lines.append(("[x] " if key in completed else "[ ] ") + title)
        if notes.strip():
            lines.extend(["", "Заметки", notes.strip()])
        st.download_button("Скачать чек-лист и заметки", "\n".join(lines).encode("utf-8-sig"),
                           file_name="MoveWise-checklist.txt", mime="text/plain",
                           icon=":material/download:", on_click="ignore")


def main():
    st.set_page_config(page_title="MoveWise · Планирование переезда", page_icon=":material/route:",
                       layout="wide", initial_sidebar_state="expanded")
    st.html(ui.ROOT / "style.css")
    today = date.today()
    try:
        cities = load_cities()
    except (OSError, ValueError) as error:
        st.error(f"Не удалось загрузить cities.json. {error}")
        return
    # Данные анкеты хранятся отдельно от виджетов и сохраняются при смене страницы.
    state.setdefault("page", next(iter(PAGES)))
    state.setdefault("plan", dict(origin="Москва", destination="Казань", adults=2, children=0, pets=0,
                                  date=None, saved=240000, income=180000, contribution=55000,
                                  expenses=125000, future=None, months=3, level="Базовый",
                                  rates=dict.fromkeys(FLEXIBLE, 100)))
    state.setdefault("manual_rates", {})
    state.setdefault("edits", {})
    state.setdefault("done", {})
    p = state.plan
    menu()
    planning = state.page == "Планирование переезда"
    if planning:
        subtitle = "Заполните анкету, и бюджет пересчитается автоматически."
    else:
        subtitle = (f"{p['origin']} → {p['destination']}　·　{p['level']}　·　"
                    f"Резерв на {p['months']} мес.")
    st.html(f'<div class="page-title">{state.page}</div><div class="subtitle">{escape(subtitle)}</div>')
    if planning:
        left, right = st.columns([1.62, 1], gap="medium")
        state.invalid = False
        with left:
            questionnaire(p, cities, today)
    if state.get("invalid"):
        st.warning("Исправьте значения в анкете, чтобы продолжить расчёт.")
        return
    try:
        r = result_for(p, p["destination"], cities, today)
        if planning:
            with right:
                ui.summary(p, r)
                st.button("Финансовый отчёт", icon=":material/monitoring:", type="primary",
                          width="stretch", on_click=navigate, args=("Финансовый отчёт",))
                ui.tiles(("В месяц после переезда", ui.tile_amount(r["monthly"], r), ""),
                         ("Можно откладывать в месяц", ui.tile_amount(r["savings"], r), "teal"))
                ui.deadline_message(p, r)
                ui.warnings(r)
                if p["children"]:
                    ui.children_costs(p, r)
        elif state.page == "Финансовый отчёт":
            ui.report(p, r, today)
        elif state.page == "Сравнение городов":
            compare(p, cities, today)
        elif state.page == "ИИ-помощник":
            assistant(p, r, cities)
            st.info("Информация носит ознакомительный характер. Сохранённые цены и правила не обновляются автоматически. "
                    "Перед поездкой сверьте правила въезда и транзита на дату выезда с официальными "
                    "источниками, а цены — с исполнителями.")
        else:
            tasks(p, cities)
    except ValueError as error:
        st.error(str(error))


if __name__ == "__main__":
    main()
