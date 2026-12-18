"""MoveWise — локальное приложение для планирования переезда."""

from datetime import date
from html import escape

import streamlit as st

import ai_assistant as ai
import views as ui
from calculations import (LEVELS, MONTHLY, ONCE, PER_PERSON, add_months, calculate,
                          checklist, load_cities, prices_for, valid_amount)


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
            В расчётах используются учебные значения. Их можно изменить в разделе планирования.
            <br><br>Анкета и отметки сохраняются только в текущем сеансе.</div>""")


def format_input(key):
    # При потере фокуса разделяем разряды и сохраняем ошибочный текст для исправления.
    raw = "".join(state[key].split())
    if raw.isdecimal() and len(raw) <= 10:
        state[key] = ui.digits(int(raw))


def money(label, value, key):
    raw = st.text_input(label, ui.digits(value), key=key, icon=":material/currency_ruble:", max_chars=24,
                        on_change=format_input, args=(key,))
    raw = "".join(raw.split())
    if raw.isdecimal() and valid_amount(int(raw)):
        return int(raw)
    st.error("Введите целое число от 0 до 1 000 000 000 ₽.")
    state.invalid = True
    return value


def choose(label, choices, current, key, **options):
    choices = list(choices)
    index = choices.index(current) if current in choices else 0
    return st.selectbox(label, choices, index=index, key=key, **options)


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
        a, b = st.columns(2)
        p["date"] = a.date_input("Дата переезда", max(p["date"] or today, today), min_value=today,
                                max_value=add_months(today, 240), format="DD.MM.YYYY", key="departure")
        with b:
            p["months"] = choose("Финансовая подушка", range(1, 13), p["months"], "reserve",
                                 format_func=lambda n: f"{n} мес.", icon=":material/shield:")
    with st.container(key="wallet"):
        ui.heading("Финансы семьи", "wallet")
        fields = [("saved", "Текущие накопления"), ("income", "Доход в месяц"),
                  ("expenses", "Расходы в месяц"), ("future", "Доход после переезда в месяц")]
        for pair in (fields[:2], fields[2:]):
            for column, (key, label) in zip(st.columns(2), pair):
                with column:
                    p[key] = money(label, p[key], key)
    with st.container(key="style"):
        ui.heading("Уровень жизни", "sliders")
        p["level"] = st.segmented_control("Уровень жизни", list(LEVELS), default=p["level"],
                                          key="level", required=True, width="stretch",
                                          label_visibility="collapsed")
        rates = LEVELS[p["level"]]
        st.caption(" · ".join(f"{MONTHLY.get(k, 'Обустройство')} ×{v / 100:g}".replace(".", ",")
                              for k, v in rates.items()) if rates else
                   "Базовые цены без наценок и скидок.")
    edit_prices(cities, p["origin"], p["destination"])


def reset_prices(route):
    state.edits.pop(route, None)
    for k in MONTHLY | ONCE:
        state.pop(f"{route}:{k}", None)


def edit_prices(cities, origin, destination):
    route = (origin, destination)
    base = prices_for(cities, *route)
    prices = state.edits.get(route, {})
    with st.expander("Настроить цены маршрута", icon=":material/tune:"):
        st.caption("Цены в рублях для уровня «Комфорт». Изменения действуют только для этого "
                   "маршрута в текущей сессии. Залог задаётся отдельно и меняется как аренда.")
        new = {}
        for title, group in [("В месяц", MONTHLY), ("Разово", ONCE)]:
            st.markdown(f"**{title}**")
            for i, (key, label) in enumerate(group.items()):
                if i % 2 == 0:
                    columns = st.columns(2)
                if key in PER_PERSON:
                    label += " на человека"
                elif key == "child":
                    label = "На одного ребёнка"
                elif key == "pet":
                    label = "Содержание одного питомца"
                elif key == "pet_ticket":
                    label = "Перевозка одного питомца"
                with columns[i % 2]:
                    amount = money(label, prices.get(key, base[key]), f"{route}:{key}")
                    if amount != base[key]:
                        new[key] = amount
        state.edits[route] = new
        st.button("Вернуть базовые цены", on_click=reset_prices, args=(route,))


def result_for(p, destination, cities, today):
    route = p["origin"], destination
    prices = prices_for(cities, *route) | state.edits.get(route, {})
    return calculate(p, prices, today)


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


def assistant(p, r, cities):
    with st.container(key="analysis"):
        ui.heading("Анализ плана", "spark")
        online, message = ai.status()
        st.badge(message if online else "Нет подключения к модели", color="green" if online else "orange")
        st.caption(f"Модель {ai.MODEL} · Анкета и расчёты передаются только локальному серверу Ollama.")
        if not online:
            st.warning(message + " Все расчёты доступны без ИИ.")
            st.button("Проверить подключение")
        ui.tiles(("Готовность", ui.percent(r["ready"]), "teal"),
                 ("Осталось собрать", ui.rub(r["gap"]), ""),
                 ("Остаток после переезда в месяц", ui.rub(r["free"]), "red" if r["free"] < 0 else "teal"))
        data = ai.context(p, r, cities)
        if st.button("Получить анализ от ИИ", type="primary", icon=":material/auto_awesome:", disabled=not online):
            with st.spinner("Модель анализирует ваш план…"):
                try:
                    state.analysis = (data, ai.analyze(data))
                except RuntimeError as error:
                    st.error(str(error))
        if "analysis" in state:
            old_data, answer = state.analysis
            if data != old_data:
                st.warning("Предыдущий анализ устарел. Запросите новый ответ для текущего плана.")
            else:
                for title, paragraph in answer.items():
                    st.html(f'<div class="advice"><strong>{title}</strong>{escape(paragraph)}</div>')
                st.caption("Модель может ошибаться. Сверяйте рекомендации с финансовым отчётом.")


def tasks(p, cities):
    route = p["origin"], p["destination"]
    international = cities[route[0]]["country"] != cities[route[1]]["country"]
    items = checklist(p, international)
    with st.container(key="tasks"):
        ui.heading("Подготовка к переезду", "list")
        progress = st.empty()
        completed = state.done.setdefault(route, set())
        for item in items:
            if st.checkbox(item, item in completed, key=f"{route}-{item}"):
                completed.add(item)
            else:
                completed.discard(item)
        count = len(completed.intersection(items))
        progress.progress(count / len(items), text=f"Выполнено {count} из {len(items)} · {count / len(items):.0%}")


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
                                  date=add_months(today, 6), saved=240000, income=180000,
                                  expenses=125000, future=165000, months=3, level="Комфорт"))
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
        st.warning("Исправьте суммы в анкете, чтобы продолжить расчёт.")
        return
    try:
        r = result_for(p, p["destination"], cities, today)
        if planning:
            with right:
                ui.summary(p, r)
                st.button("Финансовый отчёт", icon=":material/monitoring:", type="primary",
                          width="stretch", on_click=navigate, args=("Финансовый отчёт",))
                ui.tiles(("Расходы в месяц", ui.rub(r["monthly"]), ""),
                         ("Можно откладывать в месяц", ui.rub(r["savings"]), "teal"))
                ui.warnings(r)
        elif state.page == "Финансовый отчёт":
            ui.report(p, r, today)
        elif state.page == "Сравнение городов":
            compare(p, cities, today)
        elif state.page == "ИИ-помощник":
            assistant(p, r, cities)
        else:
            tasks(p, cities)
    except ValueError as error:
        st.error(str(error))


if __name__ == "__main__":
    main()
