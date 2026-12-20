"""Курс показывает, сколько рублей стоит одна единица валюты назначения."""

from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal, DecimalException, ROUND_HALF_UP
from pathlib import Path
from tempfile import NamedTemporaryFile
import xml.etree.ElementTree as ET

import requests


CODES = {"Россия": "RUB", "Канада": "CAD", "Сербия": "RSD", "Грузия": "GEL",
         "Армения": "AMD", "Казахстан": "KZT"}
URL = "https://www.cbr.ru/scripts/XML_daily.asp"
CACHE = Path.home() / ".movewise" / "cbr.xml"
# Таблица Банка России за 19.12.2026. Для котировок за 100 единиц уже учтён номинал.
BASE_DATE = "19.12.2026"
BASE = {"CAD": Decimal("57.752"), "RSD": Decimal("0.760666"), "GEL": Decimal("32.272"),
        "AMD": Decimal("0.232731"), "KZT": Decimal("0.179778")}


def number(n):
    """Форматируем суммы и курсы без лишних нулей."""
    text = format(n, ",f").replace(",", " ")
    if "." in text:
        text = text.rstrip("0").rstrip(".")
    return text.replace(".", ",")


@dataclass(frozen=True)
class Quote:
    code: str = "RUB"
    rate: Decimal = Decimal(1)
    source: str = ""

    def rubles(self, amount):
        return int((Decimal(amount) * self.rate).to_integral_value(rounding=ROUND_HALF_UP))

    def local(self, rubles):
        return (Decimal(rubles) / self.rate).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)

    def equivalent(self, rubles):
        return f"≈ {number(self.local(rubles))} {self.code}" if self.code != "RUB" else ""

    def label(self):
        return f"1 {self.code} = {number(self.rate)} ₽ · {self.source}"


def parse_rates(xml):
    """Банк России может дать курс за 1, 10, 100 или больше единиц."""
    if len(xml) > 262144 or b"<!DOCTYPE" in xml.upper():
        raise ValueError("Неожиданный формат файла курсов.")
    root = ET.fromstring(xml)
    day = datetime.strptime(root.get("Date", ""), "%d.%m.%Y").date()
    rates = {}
    for item in root.findall("Valute"):
        code = item.findtext("CharCode")
        if code not in BASE:
            continue
        nominal = int(item.findtext("Nominal") or "0")
        value = Decimal((item.findtext("Value") or "0").replace(",", "."))
        if nominal <= 0 or not value.is_finite() or not 0 < value <= 1_000_000:
            raise ValueError("Некорректная котировка.")
        rate = value / nominal
        if not Decimal("0.000001") <= rate <= 100000:
            raise ValueError("Курс вне диапазона.")
        rates[code] = rate
    if rates.keys() != BASE.keys():
        raise ValueError("Получены не все валюты.")
    return day, rates


def download():
    # Сервис получает только запрос общего справочника без анкеты и маршрута.
    response = requests.get(URL, timeout=(2, 4))
    response.raise_for_status()
    return response.content


def get_rates():
    """При сбое сохраняем последнюю пригодную таблицу. В кэше нет данных пользователя."""
    errors = (OSError, ValueError, ET.ParseError, DecimalException, LookupError)
    day = datetime.strptime(BASE_DATE, "%d.%m.%Y").date()
    rates, source = BASE, "резервная таблица ЦБ РФ"
    try:
        cached_day, cached = parse_rates(CACHE.read_bytes())
        if cached_day >= day:
            day, rates, source = cached_day, cached, "сохранённый курс ЦБ РФ"
    except errors:
        pass
    try:
        xml = download()
        fresh_day, fresh = parse_rates(xml)
        if fresh_day >= day:
            day, rates, source = fresh_day, fresh, "ЦБ РФ"
            temp = None
            try:
                CACHE.parent.mkdir(parents=True, exist_ok=True)
                with NamedTemporaryFile(dir=CACHE.parent, delete=False) as out:
                    temp = Path(out.name)
                    out.write(xml)
                temp.replace(CACHE)
            except OSError:
                source = "ЦБ РФ, без сохранения"
                if temp is not None:
                    try:
                        temp.unlink(missing_ok=True)
                    except OSError:
                        pass
    except errors:
        pass
    return rates, f"{source} · {day:%d.%m.%Y}"
