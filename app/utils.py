"""Funções auxiliares: dinheiro, datas, CPF, telefone e segurança de planilhas."""
import re
from datetime import date, datetime
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation
from zoneinfo import ZoneInfo

from flask import current_app

MAX_AMOUNT = Decimal("999999999999.99")


def today_local():
    """Data de hoje no fuso horário configurado (padrão: America/Sao_Paulo)."""
    tz = ZoneInfo(current_app.config.get("APP_TIMEZONE", "America/Sao_Paulo"))
    return datetime.now(tz).date()


def parse_money(raw):
    """Converte texto em Decimal aceitando formatos brasileiros e internacionais.

    "5.000,00" -> 5000.00 | "5000,5" -> 5000.50 | "5000.50" -> 5000.50 | "R$ 1.234" -> 1234.00
    Retorna None se o valor for inválido.
    """
    if raw is None:
        return None
    if isinstance(raw, (int, Decimal)):
        value = Decimal(raw)
    else:
        text = str(raw).strip().replace("R$", "").replace(" ", "").replace(" ", "")
        if not text or not re.fullmatch(r"[0-9.,]+", text):
            return None
        if "," in text:
            # formato brasileiro: ponto = milhar, vírgula = decimal
            if text.count(",") > 1:
                return None
            text = text.replace(".", "").replace(",", ".")
        elif text.count(".") > 1 or re.fullmatch(r"\d{1,3}(\.\d{3})+", text):
            # "1.234.567" ou "5.000" -> separador de milhar
            text = text.replace(".", "")
        try:
            value = Decimal(text)
        except InvalidOperation:
            return None
    if not value.is_finite():
        return None
    value = value.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
    if value > MAX_AMOUNT:
        return None
    return value


def format_brl(value, symbol=True):
    if value is None:
        value = Decimal("0")
    value = Decimal(value).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
    negative = value < 0
    integer, cents = f"{abs(value):.2f}".split(".")
    integer = f"{int(integer):,}".replace(",", ".")
    text = f"{integer},{cents}"
    if symbol:
        text = f"R$ {text}"
    return f"-{text}" if negative else text


def format_date(value):
    if not value:
        return "—"
    if isinstance(value, datetime):
        tz = ZoneInfo(current_app.config.get("APP_TIMEZONE", "America/Sao_Paulo"))
        if value.tzinfo is not None:
            value = value.astimezone(tz)
        return value.strftime("%d/%m/%Y %H:%M")
    if isinstance(value, date):
        return value.strftime("%d/%m/%Y")
    return str(value)


def only_digits(text):
    return re.sub(r"\D", "", text or "")


def valid_cpf(cpf):
    digits = only_digits(cpf)
    if len(digits) != 11 or digits == digits[0] * 11:
        return False
    for size in (9, 10):
        total = sum(int(digits[i]) * (size + 1 - i) for i in range(size))
        check = (total * 10) % 11 % 10
        if check != int(digits[size]):
            return False
    return True


def format_cpf(cpf):
    d = only_digits(cpf)
    if len(d) != 11:
        return cpf
    return f"{d[:3]}.{d[3:6]}.{d[6:9]}-{d[9:]}"


def format_phone(phone):
    d = only_digits(phone)
    if len(d) == 11:
        return f"({d[:2]}) {d[2:7]}-{d[7:]}"
    if len(d) == 10:
        return f"({d[:2]}) {d[2:6]}-{d[6:]}"
    return phone


def safe_cell(value):
    """Evita "injeção de fórmulas" em CSV/Excel (textos começando com = + - @)."""
    if isinstance(value, str) and value and value[0] in ("=", "+", "-", "@", "\t", "\r"):
        return "'" + value
    return value


def parse_iso_date(text):
    try:
        return date.fromisoformat(text) if text else None
    except (TypeError, ValueError):
        return None
