"""Визуальные компоненты MoveWise. Расчёты выполняются в calculations.py."""

from base64 import b64encode
from html import escape
from pathlib import Path

import plotly.graph_objects as go
import streamlit as st

from calculations import MONTHLY, ONCE, add_months, month_label, price_units


ROOT = Path(__file__).parent
TEAL = "#008577"
BLUE = "#264d76"
COLORS = [TEAL, BLUE, "#56b5ce", "#f2ad55", "#7789ce", "#58cbb4", "#e98174", "#8e79ac", "#8199ae"]
ICONS = {
    "route": '<circle cx="6" cy="18" r="3"/><circle cx="18" cy="6" r="3"/><path d="M9 18h8a3 3 0 0 0 0-6H7a3 3 0 0 1 0-6h8"/>',
    "wallet": '<rect x="3" y="6" width="18" height="15" rx="3"/><path d="m4 7 13-5v4m4 5h-5a2.5 2.5 0 0 0 0 5h5"/>',
    "sliders": '<path d="M3 7h3m5 0h10M3 17h10m5 0h3"/><circle cx="8.5" cy="7" r="2.5"/><circle cx="15.5" cy="17" r="2.5"/>',
    "chart": '<path d="M3 4v17h18M7 16l5-6 4 3 5-7"/>',
    "pie": '<path d="M10 3v11h11A9 9 0 1 1 10 3ZM14 2v8h8a9 9 0 0 0-8-8Z"/>',
    "list": '<path d="M9 6h12M9 12h12M9 18h12M3 6h1m-1 6h1m-1 6h1"/>',
    "spark": '<path d="M10 3q0 10 9 10-9 0-9 9 0-9-8-9 8 0 8-10Zm9-2v7m-3-3.5h6"/>',
}


def digits(amount):
    return f"{amount:,}".replace(",", " ")


def rub(amount):
    return digits(amount) + " ₽"


def dual(amount, result):
    extra = result["quote"].equivalent(amount)
    return f"{rub(amount)} ({extra})" if extra else rub(amount)


def tile_amount(amount, result):
    extra = result["quote"].equivalent(amount)
    return rub(amount) + (f'<small class="converted">({extra})</small>' if extra else "")


def percent(value):
    return f"{value:g}".replace(".", ",") + "%"


def duration(r):
    if r["wait"] is None:
        return "Не определён"
    if not r["wait"] and r["shortfall"]:
        return "Сейчас хватает"
    return f"{digits(r['wait'])} мес." if r["wait"] else "Цель достигнута"


def heading(title, icon):
    svg = (f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" fill="none" '
           f'stroke="{TEAL}" stroke-width="1.9" stroke-linecap="round" '
           f'stroke-linejoin="round">{ICONS[icon]}</svg>')
    image = b64encode(svg.encode()).decode()
    st.html(f'<div class="section-title"><span><img alt="" width="20" height="20" '
            f'src="data:image/svg+xml;base64,{image}"></span>{escape(title)}</div>')


def tiles(*items):
    cells = "".join(f'<div class="tile {tone}">{label}<b>{value}</b></div>'
                    for label, value, tone in items)
    st.html(f'<div class="tiles">{cells}</div>')


def table(headers, rows, highlight=()):
    # В таблице не сокращаем суммы до тысяч и миллионов.
    head = "".join(f"<th>{escape(title)}</th>" for title in headers)
    body = ""
    for row in rows:
        cells = "".join(f"<td>{escape(v)}</td>" for v in row)
        style = "best" if row[0] in highlight else ""
        body += f'<tr class="{style}">{cells}</tr>'
    st.html(f"""<div class="grid-wrap"><table class="grid">
            <thead><tr>{head}</tr></thead><tbody>{body}</tbody></table></div>""")


def summary(plan, r):
    image = b64encode((ROOT / "city.svg").read_bytes()).decode()
    kids = ""
    local = r["quote"].equivalent(r["total"])
    secondary = f'<div class="other-total">({local})</div>' if local else ""
    if plan["children"]:
        kids = f'<div class="line">В том числе на детей<strong>{tile_amount(r["kids_total"], r)}</strong></div>'
    st.html(f"""
        <div class="summary">
          <div class="hint">Необходимо для переезда</div>
          <div class="big">{rub(r['total'])}</div>
          {secondary}
          {kids}
          <img alt="" class="sky" src="data:image/svg+xml;base64,{image}">
          <div class="line">Готовность к переезду<strong class="accent">{percent(r['ready'])}</strong></div>
          <div class="track"><div style="width:{r['ready']}%"></div></div>
          <div class="line">Накоплено<strong>{tile_amount(plan['saved'], r)}</strong></div>
          <div class="line">Осталось собрать<strong>{tile_amount(r['gap'], r)}</strong></div>
          <div class="line">Срок накопления<strong>{duration(r)}</strong></div>
          <div class="line goal">Когда хватит денег<strong class="accent">{ready_month(r)}</strong></div>
        </div>""")


def ready_month(r):
    if r["wait"] is None:
        return "Нет взносов"
    if not r["wait"]:
        return "Уже накоплено"
    return month_label(r["goal"]) if r["goal"] else "Позже 9999 года"


def deadline_message(plan, r):
    if r["periods"] is None:
        return
    when = month_label(plan["date"])
    if not r["periods"]:
        if r["gap"]:
            st.warning(f"{when} · В этом месяце нужно дополнительно {dual(r['gap'], r)}. "
                       "Первый регулярный взнос будет в следующем месяце.")
        else:
            st.success(f"{when} · Сумма уже собрана.")
        return
    result = f"{when} · Взносов до переезда — {r['periods']}. "
    if r["required"]:
        result += f"Нужно откладывать минимум **{dual(r['required'], r)} в месяц**. "
    if r["shortfall"]:
        st.warning(result + f"При текущем темпе не хватит **{dual(r['shortfall'], r)}**.")
    else:
        st.success(result + f"Денег хватит. Ожидаемые накопления — **{dual(r['at_move'], r)}**.")


def warnings(r):
    if r["balance"] < 0:
        st.warning(f"Сейчас расходы выше дохода на {dual(-r['balance'], r)} в месяц. "
                   "Без изменения бюджета накопления будут уменьшаться.")
    elif not r["savings"] and r["gap"]:
        st.warning("Ежемесячный взнос равен нулю. Пока нельзя определить срок накопления.")
    if r["free"] is None:
        return
    if r["free"] < 0:
        st.warning(f"После переезда будет не хватать {dual(-r['free'], r)} в месяц.")
    elif r["free"] == 0:
        st.info("После переезда на непредвиденные расходы не останется свободных денег.")


def children_costs(plan, r):
    with st.container(key="children_costs"):
        heading(f"Дети в бюджете · {plan['children']}", "list")
        kids = r["kids"]
        rows = [("Продукты", dual(kids["food"], r)), ("Транспорт", dual(kids["transport"], r)),
                ("Сад, кружки и прочее", dual(kids["child"], r)), ("В месяц", dual(r["kids_monthly"], r)),
                ("Билеты", dual(kids["ticket"], r)), ("Документы", dual(kids["documents"], r)),
                ("Разово", dual(r["kids_once"], r))]
        table(["Расходы на всех детей", "Сумма"], rows, ["В месяц", "Разово"])
        st.markdown(f"С учётом резерва за {plan['months']} мес. в бюджет уже входит **{dual(r['kids_total'], r)}**.")
        st.caption(f"{rub(r['kids_monthly'])} × {plan['months']} + {rub(r['kids_once'])}. "
                   "Детские тарифы можно менять в разделе «Настроить цены маршрута».")


def plot(fig, height=330):
    margins = dict(t=15, b=14, l=12, r=12)
    if fig.data[0].type == "scatter":
        margins.update(l=80, b=60, r=20)
    elif fig.data[0].type == "bar":
        margins.update(b=74 if len(fig.data[0].x) > 3 else 40)
    fig.update_layout(height=height, margin=margins,
                      separators=", ", font=dict(color=BLUE, size=13),
                      paper_bgcolor="rgba(0,0,0,0)", plot_bgcolor="rgba(0,0,0,0)")
    st.plotly_chart(fig, theme=None, config={"displayModeBar": False, "scrollZoom": False})


def pie(r):
    if not r["monthly"]:
        st.info("Нет ежемесячных расходов для диаграммы.")
        return
    amounts = r["amounts"]
    keys = [k for k in MONTHLY if amounts[k]]
    fig = go.Figure(go.Pie(labels=[MONTHLY[k] for k in keys], values=[amounts[k] for k in keys],
                           customdata=[dual(amounts[k], r) for k in keys], hole=.62, sort=False,
                           marker=dict(colors=COLORS, line=dict(color="white", width=2)),
                           textinfo="none", hovertemplate="%{label}<br>%{customdata}<extra></extra>"))
    fig.update_layout(legend=dict(orientation="h", y=-.08, x=.5, xanchor="center", font_size=12))
    fig.add_annotation(text=f"<b>{rub(r['monthly'])}</b><br>в месяц", x=.5, y=.5, showarrow=False)
    plot(fig, 380)


def projection(plan, r, today):
    # При очень далёкой цели ограничиваем число точек на графике.
    end = max(1, r["wait"] or 0, r["periods"] or 0)
    months = list(range(0, end, max(1, end // 180))) + [end]
    for milestone in (r["wait"], r["periods"]):
        if milestone and milestone not in months:
            months.append(milestone)
    months.sort()
    values = [plan["saved"] + i * r["balance"] for i in months]
    dates = [add_months(today, i) for i in months]
    labels = [[month_label(d) if d else f"{digits(i)} мес.", dual(v, r)]
              for i, d, v in zip(months, dates, values)]
    fig = go.Figure(go.Scatter(x=months, y=values, fill="tozeroy", fillcolor="#e1f6f2",
                               line=dict(color=TEAL, width=3), customdata=labels,
                               mode="lines+markers" if end < 25 else "lines",
                               hovertemplate="%{customdata[0]}<br>%{customdata[1]}<extra></extra>"))
    fig.add_hline(y=r["total"], line_color=BLUE, line_dash="dot")
    if r["periods"] is not None:
        fig.add_vline(x=r["periods"], line_color="#e7a74c", line_dash="dash")
    fig.update_xaxes(title=dict(text="Месяцы от начала плана",
                                standoff=10), dtick=1 if end < 12 else None, automargin=True)
    fig.update_yaxes(tickformat=",.0f", ticksuffix=" ₽", automargin=True, gridcolor="#e7eef4", rangemode="tozero")
    plot(fig, 325)
    if values[-1] < 0:
        st.caption("Значения ниже нуля показывают расходы, на которые уже не хватит накоплений.")
    st.caption(f"Горизонтальный пунктир — цель {rub(r['total'])}. "
               + ("Вертикальный — месяц переезда." if plan["date"] else "Первый взнос — в следующем месяце."))


def report(plan, r, today):
    if r["quote"].code != "RUB":
        st.caption(r["quote"].label() + " · В скобках указан эквивалент по этому курсу.")
    tiles(("Необходимый бюджет", tile_amount(r["total"], r), "teal"),
          ("Разовые расходы", tile_amount(r["once"], r), ""),
          (f"Резерв на {plan['months']} мес.", tile_amount(r["reserve"], r), ""),
          ("Расходы в месяц", tile_amount(r["monthly"], r), ""))
    with st.container(key="projection"):
        heading("Финансовая готовность", "chart")
        st.progress(r["ready"] / 100, text=f"Собрано {percent(r['ready'])}  ·  "
                    f"{rub(plan['saved'])} из {rub(r['total'])}")
        tiles(("Осталось собрать", tile_amount(r["gap"], r), ""),
              ("Накопления в месяц", tile_amount(r["savings"], r), ""),
              ("Срок накопления", duration(r), ""),
              ("Когда хватит денег", ready_month(r), "teal"))
        deadline_message(plan, r)
        if plan["date"] is None and r["wait"]:
            st.caption("Срок рассчитан по ежемесячному взносу. Первый взнос — в следующем месяце.")
        warnings(r)
    a, b = st.columns(2)
    with a.container(key="pie"):
        heading("Расходы в месяц", "pie")
        pie(r)
    with b.container(key="chart"):
        heading("Динамика накоплений", "chart")
        projection(plan, r, today)
    free = r["free"]
    if free is None:
        st.info(f"Чтобы покрывать расходы после переезда, семье нужно **{dual(r['monthly'], r)} в месяц**. "
                "Будущий доход пока неизвестен, поэтому остаток не рассчитан.")
    else:
        tiles(("Доход после переезда", tile_amount(plan["future"], r), ""),
              ("Расходы после переезда", tile_amount(r["monthly"], r), ""),
              ("Свободно в месяц" if free >= 0 else "Не хватает в месяц",
               tile_amount(abs(free), r), "red" if free < 0 else "teal"))
    if plan["children"]:
        children_costs(plan, r)
    with st.container(key="breakdown"):
        heading("Расшифровка расходов", "list")
        units = price_units(plan)
        for title, group, total in [("Ежемесячно", MONTHLY, r["monthly"]), ("Разово", ONCE, r["once"])]:
            rows = [(label, dual(r["amounts"][key], r)) for key, label in group.items()
                    if units.get(key, 1)]
            table([title, "Сумма"], rows + [("Итого", dual(total, r))], ["Итого"])
        st.caption("К разовым затратам добавляется резерв на выбранное число месяцев. "
                   "Первый месяц аренды уже включён в резерв, залог учитывается отдельно.")


def comparison(results):
    minimum = min(r["total"] for r in results.values())
    best = [city for city, r in results.items() if r["total"] == minimum]
    st.success(f"Минимальный бюджет — {', '.join(best)} · {rub(minimum)}")
    rows = [(city, dual(r["amounts"]["rent"], r), dual(r["monthly"], r), dual(r["total"], r),
             percent(r["ready"]), duration(r)) for city, r in results.items()]
    table(["Город", "Аренда", "В месяц", "С резервом", "Готовность", "Срок"], rows, best)
    quotes = dict.fromkeys(r["quote"].label() for r in results.values() if r["quote"].code != "RUB")
    if quotes:
        st.caption("  \n".join(quotes))
    # Указываем ключ результата и соответствующий ему столбец таблицы.
    metrics = {"Бюджет с резервом": ("total", 3), "Аренда": ("rent", 1),
               "Расходы в месяц": ("monthly", 2), "Готовность": ("ready", 4),
               "Срок накопления": ("wait", 5)}
    metric = st.selectbox("Показатель на графике", list(metrics))
    key, column = metrics[metric]
    values = [r["amounts"]["rent"] if key == "rent" else r[key] for r in results.values()]
    if None in values:
        st.caption("Для городов без доступного срока накопления столбец не строится.")
    labels = [row[column].split(" (≈")[0] for row in rows]
    fig = go.Figure(go.Bar(x=list(results), y=values, text=labels, textposition="outside",
                           cliponaxis=False, marker_color=[TEAL if c in best else BLUE for c in results],
                           hovertemplate="%{x}<br>%{text}<extra></extra>"))
    fig.update_layout(bargap=.45)
    fig.update_xaxes(automargin=True, tickangle=-25 if len(results) > 3 else 0)
    fig.update_yaxes(visible=False, range=[0, max([v or 0 for v in values] + [1]) * 1.2])
    plot(fig)
    st.caption("Бирюзовым выделен минимальный бюджет с резервом для выбранного сценария расходов.")
