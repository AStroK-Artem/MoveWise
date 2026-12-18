"""Визуальные компоненты MoveWise. Расчёты выполняются в calculations.py."""

from base64 import b64encode
from html import escape
from pathlib import Path

import plotly.graph_objects as go
import streamlit as st

from calculations import MONTHLY, ONCE, add_months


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


def percent(value):
    return f"{value:g}".replace(".", ",") + "%"


def duration(r):
    if r["wait"] is None:
        return "Не определён"
    if not r["wait"] and r["shortfall"]:
        return "Сейчас хватает, к дате — нет"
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
    st.html(f"""
        <div class="summary">
          <div class="hint">Необходимо для переезда</div>
          <div class="big">{rub(r['total'])}</div>
          <img alt="" class="sky" src="data:image/svg+xml;base64,{image}">
          <div class="line">Готовность к переезду<strong class="accent">{percent(r['ready'])}</strong></div>
          <div class="track"><div style="width:{r['ready']}%"></div></div>
          <div class="line">Накоплено<strong>{rub(plan['saved'])}</strong></div>
          <div class="line">Осталось собрать<strong>{rub(r['gap'])}</strong></div>
          <div class="line">Срок накопления<strong>{duration(r)}</strong></div>
        </div>""")


def warnings(r):
    if r["balance"] < 0:
        st.warning(f"Сейчас расходы выше дохода на {rub(-r['balance'])} в месяц. "
                   "Без изменения бюджета накопления будут уменьшаться.")
        if r["shortfall"] and r["periods"]:
            st.warning(f"К дате переезда не хватит {rub(r['shortfall'])} с учётом текущего дефицита.")
    elif not r["savings"] and r["gap"]:
        st.warning("Доход равен расходам. Без дополнительных взносов достичь цели не получится.")
    if r["free"] < 0:
        st.warning(f"После переезда будет не хватать {rub(-r['free'])} в месяц.")
    elif r["free"] == 0:
        st.info("После переезда на непредвиденные расходы не останется свободных денег.")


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
                           customdata=[rub(amounts[k]) for k in keys], hole=.62, sort=False,
                           marker=dict(colors=COLORS, line=dict(color="white", width=2)),
                           textinfo="none", hovertemplate="%{label}<br>%{customdata}<extra></extra>"))
    fig.update_layout(legend=dict(orientation="h", y=-.08, x=.5, xanchor="center", font_size=12))
    fig.add_annotation(text=f"<b>{rub(r['monthly'])}</b><br>в месяц", x=.5, y=.5, showarrow=False)
    plot(fig, 380)


def projection(plan, r, today):
    # При очень далёкой цели ограничиваем число точек на графике.
    end = max(1, r["wait"] or r["periods"])
    months = list(range(0, end, max(1, end // 180))) + [end]
    values = [plan["saved"] + i * r["balance"] for i in months]
    dates = [add_months(today, i) for i in months]
    labels = [[d.strftime("%d.%m.%Y") if d else f"{digits(i)} мес.", rub(v)]
              for i, d, v in zip(months, dates, values)]
    fig = go.Figure(go.Scatter(x=months, y=values, fill="tozeroy", fillcolor="#e1f6f2",
                               line=dict(color=TEAL, width=3), customdata=labels,
                               mode="lines+markers" if end < 25 else "lines",
                               hovertemplate="%{customdata[0]}<br>%{customdata[1]}<extra></extra>"))
    fig.add_hline(y=r["total"], line_color=BLUE, line_dash="dot")
    fig.update_xaxes(title=dict(text="Месяцы до переезда" if end == r["periods"] else "Месяцы от начала плана",
                                standoff=10), dtick=1 if end < 12 else None, automargin=True)
    fig.update_yaxes(tickformat=",.0f", ticksuffix=" ₽", automargin=True, gridcolor="#e7eef4", rangemode="tozero")
    plot(fig, 325)
    if r["at_move"] < 0:
        st.caption("Значения ниже нуля показывают расходы, на которые уже не хватит накоплений.")
    st.caption(f"Пунктиром отмечена цель {rub(r['total'])}. Доход и расходы до переезда постоянны.")


def report(plan, r, today):
    tiles(("Необходимый бюджет", rub(r["total"]), "teal"),
          ("Разовые расходы", rub(r["once"]), ""),
          (f"Резерв на {plan['months']} мес.", rub(r["reserve"]), ""),
          ("Расходы в месяц", rub(r["monthly"]), ""))
    with st.container(key="projection"):
        heading("Финансовая готовность", "chart")
        st.progress(r["ready"] / 100, text=f"Собрано {percent(r['ready'])}  ·  "
                    f"{rub(plan['saved'])} из {rub(r['total'])}")
        goal = r["goal"].strftime("%d.%m.%Y") if r["goal"] else "Не определена"
        if r["wait"] and not r["goal"]:
            goal = "Позже 9999 года"
        tiles(("Осталось собрать", rub(r["gap"]), ""),
              ("Накопления в месяц", rub(r["savings"]), ""),
              ("Срок накопления", duration(r), ""),
              ("Дата достижения цели", goal, "teal"))
        if not r["gap"] and r["shortfall"]:
            st.info(f"Сегодня сумма собрана. Прогноз на дату переезда с учётом расходов — {rub(r['at_move'])}.")
        elif not r["gap"]:
            st.success("Средств уже достаточно. Обязательный взнос в месяц — 0 ₽.")
        elif not r["periods"]:
            st.warning(f"До переезда меньше месяца. Внесите {rub(r['gap'])} разово до выбранной даты.")
        else:
            message = st.success if r["savings"] >= r["required"] else st.warning
            message(f"К {plan['date']:%d.%m.%Y} нужно откладывать минимум {rub(r['required'])} "
                    f"в месяц. Полных месяцев до переезда — {r['periods']}.")
        warnings(r)
    a, b = st.columns(2)
    with a.container(key="pie"):
        heading("Расходы в месяц", "pie")
        pie(r)
    with b.container(key="chart"):
        heading("Динамика накоплений", "chart")
        projection(plan, r, today)
    free = r["free"]
    tiles(("Доход после переезда", rub(plan["future"]), ""),
          ("Расходы после переезда", rub(r["monthly"]), ""),
          ("Свободно в месяц", rub(free), "red" if free < 0 else "teal"))
    with st.container(key="breakdown"):
        heading("Расшифровка расходов", "list")
        for title, group, total in [("Ежемесячно", MONTHLY, r["monthly"]), ("Разово", ONCE, r["once"])]:
            rows = [(label, rub(r["amounts"][key])) for key, label in group.items()]
            table([title, "Сумма"], rows + [("Итого", rub(total))], ["Итого"])
        st.caption("К разовым затратам добавляется резерв на выбранное число месяцев. "
                   "Первый месяц аренды уже включён в резерв, залог учитывается отдельно.")


def comparison(results):
    minimum = min(r["total"] for r in results.values())
    best = [city for city, r in results.items() if r["total"] == minimum]
    st.success(f"Минимальный бюджет — {', '.join(best)} · {rub(minimum)}")
    rows = [(city, rub(r["amounts"]["rent"]), rub(r["monthly"]), rub(r["total"]),
             percent(r["ready"]), duration(r)) for city, r in results.items()]
    table(["Город", "Аренда", "В месяц", "С резервом", "Готовность", "Срок"], rows, best)
    # Указываем ключ результата и соответствующий ему столбец таблицы.
    metrics = {"Бюджет с резервом": ("total", 3), "Аренда": ("rent", 1),
               "Расходы в месяц": ("monthly", 2), "Готовность": ("ready", 4),
               "Срок накопления": ("wait", 5)}
    metric = st.selectbox("Показатель на графике", list(metrics))
    key, column = metrics[metric]
    values = [r["amounts"]["rent"] if key == "rent" else r[key] for r in results.values()]
    if None in values:
        st.caption("Для городов без доступного срока накопления столбец не строится.")
    labels = [row[column] for row in rows]
    fig = go.Figure(go.Bar(x=list(results), y=values, text=labels, textposition="outside",
                           cliponaxis=False, marker_color=[TEAL if c in best else BLUE for c in results],
                           hovertemplate="%{x}<br>%{text}<extra></extra>"))
    fig.update_layout(bargap=.45)
    fig.update_xaxes(automargin=True, tickangle=-25 if len(results) > 3 else 0)
    fig.update_yaxes(visible=False, range=[0, max([v or 0 for v in values] + [1]) * 1.2])
    plot(fig)
    st.caption("Бирюзовым выделен минимальный бюджет с резервом при выбранном уровне жизни.")
