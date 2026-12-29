"""GM Finanças — controle pessoal de dívidas e valores a receber.

Backend Flask + SQLite. Todas as rotas internas exigem login (negação por
padrão) e todas as regras financeiras são validadas no servidor.
"""
from __future__ import annotations

import hashlib
import hmac
import io
import json
import os
import re
import sys
import secrets
import smtplib
import sqlite3
import threading
import time
import unicodedata
from collections import defaultdict, deque
from contextlib import contextmanager
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal, InvalidOperation
from email.message import EmailMessage
from pathlib import Path
from urllib.parse import quote, urlsplit
from zoneinfo import ZoneInfo

from flask import (Flask, abort, current_app, flash, g, jsonify, redirect,
                   render_template, request, send_file, session, url_for)
from markupsafe import Markup
from werkzeug.security import check_password_hash, generate_password_hash

BASE_DIR = Path(__file__).resolve().parent

METHODS = ["PIX", "Dinheiro", "Transferência", "Outro"]
EXPENSE_METHODS = ["Cartão de crédito", "Cartão de débito", "PIX", "Dinheiro", "Boleto", "Outro"]
EXPENSE_CATEGORIES = ["Alimentação", "Mercado", "Transporte", "Moradia", "Contas", "Saúde", "Lazer",
                      "Compras", "Assinaturas", "Educação", "Outros"]
MAX_CENTS = 99_999_999_999          # R$ 999.999.999,99
MIN_PASSWORD = 10
LOCK_AFTER = 5                       # tentativas erradas antes de bloquear
LOCK_MINUTES = 15
MONTHS_ABBR = ["jan", "fev", "mar", "abr", "mai", "jun",
               "jul", "ago", "set", "out", "nov", "dez"]
MONTHS_FULL = ["janeiro", "fevereiro", "março", "abril", "maio", "junho",
               "julho", "agosto", "setembro", "outubro", "novembro", "dezembro"]

PUBLIC_ENDPOINTS = {"index", "login", "login_post", "forgot", "forgot_post",
                    "reset", "reset_post", "robots", "static", "setup", "setup_post"}
EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")

# --------------------------------------------------------------------------
# Ícones (traço, estilo Lucide) — renderizados inline para não depender de CDN
# --------------------------------------------------------------------------
ICONS = {
    "card": '<rect width="20" height="14" x="2" y="5" rx="2"/><line x1="2" x2="22" y1="10" y2="10"/>',
    "sun": '<circle cx="12" cy="12" r="4"/><path d="M12 2v2"/><path d="M12 20v2"/><path d="m4.93 4.93 1.41 1.41"/><path d="m17.66 17.66 1.41 1.41"/><path d="M2 12h2"/><path d="M20 12h2"/><path d="m6.34 17.66-1.41 1.41"/><path d="m19.07 4.93-1.41 1.41"/>',
    "moon": '<path d="M12 3a6 6 0 0 0 9 9 9 9 0 1 1-9-9Z"/>',
    "message": '<path d="M7.9 20A9 9 0 1 0 4 16.1L2 22Z"/>',
    "copy": '<rect width="14" height="14" x="8" y="8" rx="2"/><path d="M4 16c-1.1 0-2-.9-2-2V4c0-1.1.9-2 2-2h10c1.1 0 2 .9 2 2"/>',
    "arrow-up-right": '<path d="M7 7h10v10"/><path d="M7 17 17 7"/>',
    "trophy": '<path d="M6 9H4.5a2.5 2.5 0 0 1 0-5H6"/><path d="M18 9h1.5a2.5 2.5 0 0 0 0-5H18"/><path d="M4 22h16"/><path d="M10 14.66V17c0 .55-.47.98-.97 1.21C7.85 18.75 7 20.24 7 22"/><path d="M14 14.66V17c0 .55.47.98.97 1.21C16.15 18.75 17 20.24 17 22"/><path d="M18 2H6v7a6 6 0 0 0 12 0V2Z"/>',
    "dashboard": '<rect width="7" height="9" x="3" y="3" rx="1"/><rect width="7" height="5" x="14" y="3" rx="1"/><rect width="7" height="9" x="14" y="12" rx="1"/><rect width="7" height="5" x="3" y="16" rx="1"/>',
    "users": '<path d="M16 21v-2a4 4 0 0 0-4-4H6a4 4 0 0 0-4 4v2"/><circle cx="9" cy="7" r="4"/><path d="M22 21v-2a4 4 0 0 0-3-3.87"/><path d="M16 3.13a4 4 0 0 1 0 7.75"/>',
    "user": '<path d="M19 21v-2a4 4 0 0 0-4-4H9a4 4 0 0 0-4 4v2"/><circle cx="12" cy="7" r="4"/>',
    "history": '<path d="M3 12a9 9 0 1 0 9-9 9.75 9.75 0 0 0-6.74 2.74L3 8"/><path d="M3 3v5h5"/><path d="M12 7v5l4 2"/>',
    "chart": '<path d="M3 3v18h18"/><path d="M18 17V9"/><path d="M13 17V5"/><path d="M8 17v-3"/>',
    "shield": '<path d="M20 13c0 5-3.5 7.5-7.66 8.95a1 1 0 0 1-.67-.01C7.5 20.5 4 18 4 13V6a1 1 0 0 1 1-1c2 0 4.5-1.2 6.24-2.72a1.17 1.17 0 0 1 1.52 0C14.51 3.81 17 5 19 5a1 1 0 0 1 1 1z"/><path d="m9 12 2 2 4-4"/>',
    "logout": '<path d="M9 21H5a2 2 0 0 1-2-2V5a2 2 0 0 1 2-2h4"/><polyline points="16 17 21 12 16 7"/><line x1="21" x2="9" y1="12" y2="12"/>',
    "plus": '<path d="M5 12h14"/><path d="M12 5v14"/>',
    "wallet": '<path d="M19 7V4a1 1 0 0 0-1-1H5a2 2 0 0 0 0 4h15a1 1 0 0 1 1 1v4h-3a2 2 0 0 0 0 4h3a1 1 0 0 0 1-1v-2a1 1 0 0 0-1-1"/><path d="M3 5v14a2 2 0 0 0 2 2h15a1 1 0 0 0 1-1v-4"/>',
    "trend": '<polyline points="22 7 13.5 15.5 8.5 10.5 2 17"/><polyline points="16 7 22 7 22 13"/>',
    "hourglass": '<path d="M5 22h14"/><path d="M5 2h14"/><path d="M17 22v-4.172a2 2 0 0 0-.586-1.414L12 12l-4.414 4.414A2 2 0 0 0 7 17.828V22"/><path d="M7 2v4.172a2 2 0 0 0 .586 1.414L12 12l4.414-4.414A2 2 0 0 0 17 6.172V2"/>',
    "check-circle": '<circle cx="12" cy="12" r="10"/><path d="m9 12 2 2 4-4"/>',
    "alert": '<path d="m21.73 18-8-14a2 2 0 0 0-3.48 0l-8 14A2 2 0 0 0 4 21h16a2 2 0 0 0 1.73-3"/><path d="M12 9v4"/><path d="M12 17h.01"/>',
    "search": '<circle cx="11" cy="11" r="8"/><path d="m21 21-4.3-4.3"/>',
    "pencil": '<path d="M21.174 6.812a1 1 0 0 0-3.986-3.987L3.842 16.174a2 2 0 0 0-.5.83l-1.321 4.352a.5.5 0 0 0 .623.622l4.353-1.32a2 2 0 0 0 .83-.497z"/><path d="m15 5 4 4"/>',
    "trash": '<path d="M3 6h18"/><path d="M19 6v14c0 1-1 2-2 2H7c-1 0-2-1-2-2V6"/><path d="M8 6V4c0-1 1-2 2-2h4c1 0 2 1 2 2v2"/>',
    "download": '<path d="M21 15v4a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2v-4"/><polyline points="7 10 12 15 17 10"/><line x1="12" x2="12" y1="15" y2="3"/>',
    "file": '<path d="M15 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V7Z"/><path d="M14 2v4a2 2 0 0 0 2 2h4"/><path d="M10 9H8"/><path d="M16 13H8"/><path d="M16 17H8"/>',
    "sheet": '<path d="M12 3v18"/><rect width="18" height="18" x="3" y="3" rx="2"/><path d="M3 9h18"/><path d="M3 15h18"/>',
    "x": '<path d="M18 6 6 18"/><path d="m6 6 12 12"/>',
    "arrow-left": '<path d="m12 19-7-7 7-7"/><path d="M19 12H5"/>',
    "arrow-down-left": '<path d="M17 7 7 17"/><path d="M17 17H7V7"/>',
    "arrow-right": '<path d="M5 12h14"/><path d="m12 5 7 7-7 7"/>',
    "eye": '<path d="M2.062 12.348a1 1 0 0 1 0-.696 10.75 10.75 0 0 1 19.876 0 1 1 0 0 1 0 .696 10.75 10.75 0 0 1-19.876 0"/><circle cx="12" cy="12" r="3"/>',
    "lock": '<rect width="18" height="11" x="3" y="11" rx="2" ry="2"/><path d="M7 11V7a5 5 0 0 1 10 0v4"/>',
    "mail": '<rect width="20" height="16" x="2" y="4" rx="2"/><path d="m22 7-10 5L2 7"/>',
    "phone": '<path d="M22 16.92v3a2 2 0 0 1-2.18 2 19.79 19.79 0 0 1-8.63-3.07 19.5 19.5 0 0 1-6-6 19.79 19.79 0 0 1-3.07-8.67A2 2 0 0 1 4.11 2h3a2 2 0 0 1 2 1.72 12.84 12.84 0 0 0 .7 2.81 2 2 0 0 1-.45 2.11L8.09 9.91a16 16 0 0 0 6 6l1.27-1.27a2 2 0 0 1 2.11-.45 12.84 12.84 0 0 0 2.81.7A2 2 0 0 1 22 16.92z"/>',
    "calendar": '<path d="M8 2v4"/><path d="M16 2v4"/><rect width="18" height="18" x="3" y="4" rx="2"/><path d="M3 10h18"/>',
    "database": '<ellipse cx="12" cy="5" rx="9" ry="3"/><path d="M3 5V19A9 3 0 0 0 21 19V5"/><path d="M3 12A9 3 0 0 0 21 12"/>',
    "menu": '<line x1="4" x2="20" y1="12" y2="12"/><line x1="4" x2="20" y1="6" y2="6"/><line x1="4" x2="20" y1="18" y2="18"/>',
    "banknote": '<rect width="20" height="12" x="2" y="6" rx="2"/><circle cx="12" cy="12" r="2"/><path d="M6 12h.01M18 12h.01"/>',
    "landmark": '<line x1="3" x2="21" y1="22" y2="22"/><line x1="6" x2="6" y1="18" y2="11"/><line x1="10" x2="10" y1="18" y2="11"/><line x1="14" x2="14" y1="18" y2="11"/><line x1="18" x2="18" y1="18" y2="11"/><polygon points="12 2 20 7 4 7"/>',
    "key": '<path d="m21 2-2 2m-7.61 7.61a5.5 5.5 0 1 1-7.778 7.778 5.5 5.5 0 0 1 7.777-7.777zm0 0L15.5 7.5m0 0 3 3L22 7l-3-3m-3.5 3.5L19 4"/>',
    "check": '<path d="M20 6 9 17l-5-5"/>',
    "info": '<circle cx="12" cy="12" r="10"/><path d="M12 16v-4"/><path d="M12 8h.01"/>',
    "chevron-right": '<path d="m9 18 6-6-6-6"/>',
    "chevron-left": '<path d="m15 18-6-6 6-6"/>',
    "sparkle": '<path d="M12 3l1.9 5.1L19 10l-5.1 1.9L12 17l-1.9-5.1L5 10l5.1-1.9z"/>',
}


def icon(name: str, size: int = 20, cls: str = "") -> Markup:
    body = ICONS.get(name, "")
    return Markup(
        f'<svg class="icon {cls}" width="{size}" height="{size}" viewBox="0 0 24 24" '
        f'fill="none" stroke="currentColor" stroke-width="1.75" stroke-linecap="round" '
        f'stroke-linejoin="round" aria-hidden="true">{body}</svg>')


# --------------------------------------------------------------------------
# Utilidades gerais
# --------------------------------------------------------------------------
def tzinfo():
    name = current_app.config.get("TIMEZONE", "America/Sao_Paulo")
    try:
        return ZoneInfo(name)
    except Exception:
        return timezone(timedelta(hours=-3))


def now_local() -> datetime:
    return datetime.now(tzinfo())


def today() -> date:
    return now_local().date()


def iso_now() -> str:
    return now_local().strftime("%Y-%m-%d %H:%M:%S")


def normalize(s) -> str:
    s = unicodedata.normalize("NFKD", str(s or ""))
    return "".join(c for c in s if not unicodedata.combining(c)).casefold()


_CTRL = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]")


def clean(s, multiline=False) -> str:
    s = _CTRL.sub("", str(s or "")).replace("\r\n", "\n").replace("\r", "\n")
    s = s.strip()
    if not multiline:
        s = re.sub(r"\s+", " ", s)
    return s


def parse_money(s) -> int:
    """'1.234,56' | '1234,56' | '1234.56' -> centavos (int). Levanta ValueError."""
    raw = str(s or "").replace("R$", "").replace(" ", "").replace(" ", "").strip()
    if not raw or not re.fullmatch(r"[0-9.,]+", raw):
        raise ValueError("valor inválido")
    if "," in raw:
        raw = raw.replace(".", "").replace(",", ".")
    elif raw.count(".") > 1:
        raw = raw.replace(".", "")
    elif "." in raw:
        left, right = raw.split(".")
        if len(right) == 3:          # 1.234 -> milhar
            raw = left + right
    try:
        d = Decimal(raw)
    except InvalidOperation as exc:
        raise ValueError("valor inválido") from exc
    if d != d.quantize(Decimal("0.01")):
        raise ValueError("máximo de 2 casas decimais")
    return int(d * 100)


def parse_date(s) -> date:
    s = str(s or "").strip()
    for fmt in ("%Y-%m-%d", "%d/%m/%Y"):
        try:
            d = datetime.strptime(s, fmt).date()
            if d.year < 2000 or d.year > 2100:
                raise ValueError("data fora do intervalo")
            return d
        except ValueError:
            continue
    raise ValueError("data inválida")


def brl(cents) -> str:
    cents = int(cents or 0)
    neg = cents < 0
    v = f"{abs(cents) / 100:,.2f}".replace(",", "X").replace(".", ",").replace("X", ".")
    return f"{'-' if neg else ''}R$ {v}"


def whatsapp_link(d) -> str:
    """Link wa.me com mensagem de cobrança educada; vazio se não houver telefone válido."""
    digits = re.sub(r"\D", "", str(d.get("contact") or ""))
    if digits.startswith("00"):
        digits = digits[2:]
    if len(digits) in (10, 11):
        digits = "55" + digits
    if not 12 <= len(digits) <= 15:
        return ""
    first = str(d.get("name") or "").split()[0] if str(d.get("name") or "").strip() else ""
    msg = (f"Olá{', ' + first if first else ''}! Tudo bem? Passando para lembrar do saldo de "
           f"{brl(d['remaining_cents'])} com vencimento em {date_br(d['due_date'])}. "
           "Qualquer dúvida estou à disposição. Obrigado!")
    return f"https://wa.me/{digits}?text={quote(msg)}"


def brl_input(cents) -> str:
    return brl(cents).replace("R$ ", "").replace("-", "")


def date_br(v) -> str:
    if not v:
        return "—"
    if isinstance(v, str):
        v = v[:10]
        try:
            v = date.fromisoformat(v)
        except ValueError:
            return v
    return v.strftime("%d/%m/%Y")


def datetime_br(v) -> str:
    if not v:
        return "—"
    try:
        return datetime.strptime(v[:19], "%Y-%m-%d %H:%M:%S").strftime("%d/%m/%Y %H:%M")
    except ValueError:
        return str(v)


def initials(name) -> str:
    parts = [p for p in re.split(r"\s+", str(name or "").strip()) if p]
    if not parts:
        return "?"
    if len(parts) == 1:
        return parts[0][:2].upper()
    return (parts[0][0] + parts[-1][0]).upper()


def month_keys(d_from: date, d_to: date):
    y, m, keys = d_from.year, d_from.month, []
    while (y, m) <= (d_to.year, d_to.month):
        keys.append(f"{y:04d}-{m:02d}")
        m += 1
        if m > 12:
            y, m = y + 1, 1
    return keys


def month_label(ym: str, full=False, with_year=False) -> str:
    y, m = ym.split("-")
    if full:
        return f"{MONTHS_FULL[int(m) - 1]} de {y}"
    if with_year:
        return f"{MONTHS_ABBR[int(m) - 1]}/{y[2:]}"
    return MONTHS_ABBR[int(m) - 1]


def greeting() -> str:
    h = now_local().hour
    return "Bom dia" if h < 12 else ("Boa tarde" if h < 18 else "Boa noite")


def safe_next(url) -> str | None:
    if url and url.startswith("/") and not url.startswith("//") and "\\" not in url:
        return url
    return None


def wants_json() -> bool:
    return (request.headers.get("X-Requested-With") == "fetch"
            or "application/json" in request.headers.get("Accept", ""))


class ValidationError(Exception):
    def __init__(self, errors: dict):
        super().__init__("validation")
        self.errors = errors


class RateLimiter:
    def __init__(self):
        self.hits = defaultdict(deque)
        self.lock = threading.Lock()

    def count(self, key, window):
        now = time.time()
        with self.lock:
            q = self.hits[key]
            while q and q[0] < now - window:
                q.popleft()
            return len(q)

    def add(self, key):
        with self.lock:
            self.hits[key].append(time.time())

    def reset(self, key):
        with self.lock:
            self.hits.pop(key, None)


limiter = RateLimiter()


# --------------------------------------------------------------------------
# Banco de dados
# --------------------------------------------------------------------------
SCHEMA = """
CREATE TABLE IF NOT EXISTS users(
  id INTEGER PRIMARY KEY,
  email TEXT NOT NULL UNIQUE COLLATE NOCASE,
  password_hash TEXT NOT NULL,
  failed_attempts INTEGER NOT NULL DEFAULT 0,
  locked_until TEXT,
  last_login TEXT,
  created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS debtors(
  id INTEGER PRIMARY KEY,
  name TEXT NOT NULL,
  contact TEXT,
  total_cents INTEGER NOT NULL CHECK(total_cents > 0),
  created_date TEXT NOT NULL,
  due_date TEXT NOT NULL,
  description TEXT,
  notes TEXT,
  created_at TEXT NOT NULL,
  updated_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS payments(
  id INTEGER PRIMARY KEY,
  debtor_id INTEGER NOT NULL REFERENCES debtors(id) ON DELETE CASCADE,
  amount_cents INTEGER NOT NULL CHECK(amount_cents > 0),
  paid_date TEXT NOT NULL,
  method TEXT NOT NULL,
  notes TEXT,
  created_at TEXT NOT NULL,
  updated_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_payments_debtor ON payments(debtor_id);
CREATE INDEX IF NOT EXISTS idx_payments_date ON payments(paid_date);
CREATE TABLE IF NOT EXISTS expenses(
  id INTEGER PRIMARY KEY,
  description TEXT NOT NULL,
  amount_cents INTEGER NOT NULL CHECK(amount_cents > 0),
  spent_date TEXT NOT NULL,
  category TEXT NOT NULL,
  method TEXT NOT NULL,
  card TEXT,
  notes TEXT,
  created_at TEXT NOT NULL,
  updated_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_expenses_date ON expenses(spent_date);
CREATE TABLE IF NOT EXISTS audit_log(
  id INTEGER PRIMARY KEY,
  ts TEXT NOT NULL,
  user_email TEXT,
  action TEXT NOT NULL,
  entity TEXT NOT NULL,
  entity_id INTEGER,
  debtor_id INTEGER,
  debtor_name TEXT,
  summary TEXT NOT NULL,
  before_json TEXT,
  after_json TEXT,
  ip TEXT
);
CREATE INDEX IF NOT EXISTS idx_audit_debtor ON audit_log(debtor_id);
CREATE TABLE IF NOT EXISTS password_resets(
  id INTEGER PRIMARY KEY,
  user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
  token_hash TEXT NOT NULL UNIQUE,
  expires_at TEXT NOT NULL,
  used_at TEXT,
  created_at TEXT NOT NULL
);
"""


# --------------------------------------------------------------------------
# Banco de dados: PostgreSQL (produção / Supabase) ou SQLite (uso local e testes)
# --------------------------------------------------------------------------
PG_LOCK_ID = 727311      # trava global: serializa as gravações (equivale ao BEGIN IMMEDIATE do SQLite)

SCHEMA_PG = [
    """CREATE TABLE IF NOT EXISTS users(
  id BIGINT GENERATED BY DEFAULT AS IDENTITY PRIMARY KEY,
  email TEXT NOT NULL,
  password_hash TEXT NOT NULL,
  failed_attempts INTEGER NOT NULL DEFAULT 0,
  locked_until TEXT,
  last_login TEXT,
  created_at TEXT NOT NULL)""",
    "CREATE UNIQUE INDEX IF NOT EXISTS users_email_lower_uq ON users (lower(email))",
    """CREATE TABLE IF NOT EXISTS debtors(
  id BIGINT GENERATED BY DEFAULT AS IDENTITY PRIMARY KEY,
  name TEXT NOT NULL,
  contact TEXT,
  total_cents BIGINT NOT NULL CHECK(total_cents > 0),
  created_date TEXT NOT NULL,
  due_date TEXT NOT NULL,
  description TEXT,
  notes TEXT,
  created_at TEXT NOT NULL,
  updated_at TEXT NOT NULL)""",
    """CREATE TABLE IF NOT EXISTS payments(
  id BIGINT GENERATED BY DEFAULT AS IDENTITY PRIMARY KEY,
  debtor_id BIGINT NOT NULL REFERENCES debtors(id) ON DELETE CASCADE,
  amount_cents BIGINT NOT NULL CHECK(amount_cents > 0),
  paid_date TEXT NOT NULL,
  method TEXT NOT NULL,
  notes TEXT,
  created_at TEXT NOT NULL,
  updated_at TEXT NOT NULL)""",
    "CREATE INDEX IF NOT EXISTS idx_payments_debtor ON payments(debtor_id)",
    "CREATE INDEX IF NOT EXISTS idx_payments_date ON payments(paid_date)",
    """CREATE TABLE IF NOT EXISTS expenses(
  id BIGINT GENERATED BY DEFAULT AS IDENTITY PRIMARY KEY,
  description TEXT NOT NULL,
  amount_cents BIGINT NOT NULL CHECK(amount_cents > 0),
  spent_date TEXT NOT NULL,
  category TEXT NOT NULL,
  method TEXT NOT NULL,
  card TEXT,
  notes TEXT,
  created_at TEXT NOT NULL,
  updated_at TEXT NOT NULL)""",
    "CREATE INDEX IF NOT EXISTS idx_expenses_date ON expenses(spent_date)",
    """CREATE TABLE IF NOT EXISTS audit_log(
  id BIGINT GENERATED BY DEFAULT AS IDENTITY PRIMARY KEY,
  ts TEXT NOT NULL,
  user_email TEXT,
  action TEXT NOT NULL,
  entity TEXT NOT NULL,
  entity_id BIGINT,
  debtor_id BIGINT,
  debtor_name TEXT,
  summary TEXT NOT NULL,
  before_json TEXT,
  after_json TEXT,
  ip TEXT)""",
    "CREATE INDEX IF NOT EXISTS idx_audit_debtor ON audit_log(debtor_id)",
    """CREATE TABLE IF NOT EXISTS password_resets(
  id BIGINT GENERATED BY DEFAULT AS IDENTITY PRIMARY KEY,
  user_id BIGINT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
  token_hash TEXT NOT NULL UNIQUE,
  expires_at TEXT NOT NULL,
  used_at TEXT,
  created_at TEXT NOT NULL)""",
    # Supabase expõe o schema public por uma API REST. RLS ligada e sem políticas = a API
    # pública não enxerga nada; o sistema acessa direto pela conexão do banco (que ignora RLS).
    "ALTER TABLE users ENABLE ROW LEVEL SECURITY",
    "ALTER TABLE debtors ENABLE ROW LEVEL SECURITY",
    "ALTER TABLE payments ENABLE ROW LEVEL SECURITY",
    "ALTER TABLE audit_log ENABLE ROW LEVEL SECURITY",
    "ALTER TABLE password_resets ENABLE ROW LEVEL SECURITY",
    "ALTER TABLE expenses ENABLE ROW LEVEL SECURITY",
    """DO $$
BEGIN
  REVOKE ALL ON TABLE users, debtors, payments, audit_log, password_resets, expenses FROM anon, authenticated;
EXCEPTION WHEN undefined_object THEN NULL;
END $$""",
]


class DatabaseUnavailable(Exception):
    """Não foi possível conectar ao banco de dados."""


class HybridRow(dict):
    """Linha com acesso por nome (row["x"]) e por posição (row[0]), como sqlite3.Row."""
    def __getitem__(self, key):
        if isinstance(key, int):
            return list(self.values())[key]
        return super().__getitem__(key)


def normalize_db_url(url: str) -> str:
    url = url.strip()
    if url.startswith("postgres://"):
        url = "postgresql://" + url[len("postgres://"):]
    if "sslmode=" not in url and (urlsplit(url).hostname or "") not in ("localhost", "127.0.0.1", "::1"):
        url += ("&" if "?" in url else "?") + "sslmode=require"
    return url


def pg_connect(url: str):
    """Conexão psycopg 3 em autocommit. Sem prepared statements (o pooler do Supabase não os aceita)."""
    import psycopg
    from psycopg.rows import dict_row
    return psycopg.connect(normalize_db_url(url), autocommit=True, row_factory=dict_row,
                           prepare_threshold=None, connect_timeout=10)


_pg_sql_cache: dict = {}


def to_pg_sql(sql: str) -> str:
    """Placeholders '?' -> '%s' (e '%' literal escapado). Todo valor segue como parâmetro (sem SQL injection)."""
    out = _pg_sql_cache.get(sql)
    if out is None:
        out = _pg_sql_cache[sql] = sql.replace("%", "%%").replace("?", "%s")
    return out


class PgResult:
    def __init__(self, cur, lastrowid=None):
        self.cur, self.lastrowid = cur, lastrowid

    def fetchone(self):
        row = self.cur.fetchone()
        return HybridRow(row) if row is not None else None

    def fetchall(self):
        return [HybridRow(r) for r in self.cur.fetchall()]

    def __iter__(self):
        return iter(self.fetchall())

    @property
    def rowcount(self):
        return self.cur.rowcount


class PgDB:
    """Mesma interface usada com o SQLite (execute/close), sobre uma conexão PostgreSQL."""
    is_pg = True

    def __init__(self, raw):
        self.raw = raw

    def execute(self, sql, params=()):
        pg = to_pg_sql(sql)
        wants_id = pg.lstrip()[:6].upper() == "INSERT" and "RETURNING" not in pg.upper()
        if wants_id:
            pg += " RETURNING id"
        cur = self.raw.execute(pg, tuple(params))
        last = None
        if wants_id:
            row = cur.fetchone()
            last = row["id"] if row else None
        return PgResult(cur, last)

    def close(self):
        try:
            self.raw.close()
        except Exception:
            pass


def connect(path) -> sqlite3.Connection:
    con = sqlite3.connect(str(path), timeout=20, isolation_level=None)
    con.row_factory = sqlite3.Row
    con.execute("PRAGMA foreign_keys=ON")
    con.execute("PRAGMA journal_mode=WAL")
    con.execute("PRAGMA synchronous=FULL")
    con.create_function("norm", 1, normalize, deterministic=True)
    return con


def is_pg(db) -> bool:
    return isinstance(db, PgDB)


def using_pg() -> bool:
    return bool(current_app.config.get("DATABASE_URL"))


def open_db(cfg):
    """Abre o banco configurado: PostgreSQL se houver DATABASE_URL, senão o arquivo SQLite."""
    url = cfg.get("DATABASE_URL")
    if not url:
        return connect(cfg["DATABASE"])
    factory = cfg.get("PG_FACTORY") or pg_connect
    last = None
    for attempt in range(3):                       # o Supabase pode demorar a "acordar"
        try:
            return PgDB(factory(url))
        except Exception as exc:                   # noqa: BLE001 - qualquer falha de conexão
            last = exc
            time.sleep(0.6 * (attempt + 1))
    raise DatabaseUnavailable(str(last))


def get_db():
    if "db" not in g:
        g.db = open_db(current_app.config)
    return g.db


@contextmanager
def transaction(db):
    if is_pg(db):
        db.execute("BEGIN")
        db.execute(f"SELECT pg_advisory_xact_lock({PG_LOCK_ID})")
    else:
        db.execute("BEGIN IMMEDIATE")
    try:
        yield db
        db.execute("COMMIT")
    except BaseException:
        try:
            db.execute("ROLLBACK")
        except Exception:                          # conexão já caiu: nada a desfazer
            pass
        raise


_NOT_COLUMNS = {"FOREIGN", "CHECK", "PRIMARY", "UNIQUE", "CONSTRAINT"}


def expected_pg_columns() -> dict:
    """{tabela: {colunas}} lido do próprio SCHEMA_PG (uma única fonte da verdade)."""
    out = {}
    for stmt in SCHEMA_PG:
        m = re.match(r"\s*CREATE TABLE IF NOT EXISTS (\w+)\(", stmt)
        if m:
            cols = set()
            for line in stmt.splitlines()[1:]:
                w = re.match(r"\s+(\w+)\s", line)
                if w and w.group(1).upper() not in _NOT_COLUMNS:
                    cols.add(w.group(1))
            out[m.group(1)] = cols
    return out


def fix_incompatible_pg_tables(con):
    """O banco pode ter tabelas de mesmo nome criadas por OUTRO sistema (colunas diferentes).
    Se estiverem todas vazias, são recriadas; se tiverem dados, o sistema para e explica, sem apagar nada."""
    existing, conflicts = {}, {}
    for table, cols in expected_pg_columns().items():
        have = {r[0] for r in con.execute(
            "SELECT column_name FROM information_schema.columns WHERE table_schema = current_schema() "
            "AND table_name = ?", (table,)).fetchall()}
        if have:
            existing[table] = have
            if cols - have:
                conflicts[table] = sorted(cols - have)
    if not conflicts:
        return
    counts = {t: int(con.execute(f'SELECT COUNT(*) FROM "{t}"').fetchone()[0]) for t in existing}   # nomes fixos
    if any(counts.values()):
        detail = "; ".join(f"{t} (faltam: {', '.join(c)})" for t, c in conflicts.items())
        filled = ", ".join(f"{t}={n} linhas" for t, n in counts.items() if n)
        raise RuntimeError(
            "O banco já tem tabelas de outro sistema, com dados e colunas diferentes: " + detail +
            f". Tabelas com dados: {filled}. Nada foi apagado. Use um projeto/banco novo no Supabase para o GM Finanças, "
            "ou apague essas tabelas pelo SQL Editor se tiver certeza de que são só testes.")
    for table in existing:                            # todas vazias: seguro recriar
        con.execute(f'DROP TABLE IF EXISTS "{table}" CASCADE')
    print(f"[GM Finanças] Tabelas antigas e vazias recriadas: {', '.join(sorted(existing))}", file=sys.stderr)


def init_db(cfg):
    con = open_db(cfg)
    try:
        if is_pg(con):
            with transaction(con):                 # DDL do PostgreSQL é transacional
                fix_incompatible_pg_tables(con)
                for stmt in SCHEMA_PG:
                    try:
                        con.execute(stmt)
                    except Exception as e:
                        raise RuntimeError(f"Falha ao preparar o banco em: {' '.join(stmt.split())[:90]}… -> {e}") from e
        else:
            con.executescript(SCHEMA)
    finally:
        con.close()


_ACC_FROM = "áàâãäåéèêëíìîïóòôõöúùûüçñýÿÁÀÂÃÄÅÉÈÊËÍÌÎÏÓÒÔÕÖÚÙÛÜÇÑÝ"
_ACC_TO = "aaaaaaeeeeiiiiooooouuuucnyyAAAAAAEEEEIIIIOOOOOUUUUCNY"


def norm_expr(db, col: str) -> str:
    """Expressão SQL 'sem acento e sem maiúsculas' equivalente à função normalize()."""
    if is_pg(db):
        return f"lower(translate({col}, '{_ACC_FROM}', '{_ACC_TO}'))"
    return f"norm({col})"


def audit(db, action, entity, summary, entity_id=None, before=None, after=None,
          debtor_id=None, debtor_name=None, email=None):
    if email is None:
        user = g.get("user")
        email = user["email"] if user else session.get("email")
    db.execute(
        "INSERT INTO audit_log(ts,user_email,action,entity,entity_id,debtor_id,debtor_name,"
        "summary,before_json,after_json,ip) VALUES(?,?,?,?,?,?,?,?,?,?,?)",
        (iso_now(), email, action, entity, entity_id, debtor_id, debtor_name, summary,
         json.dumps(before, ensure_ascii=False, default=str) if before is not None else None,
         json.dumps(after, ensure_ascii=False, default=str) if after is not None else None,
         request.remote_addr if request else None))


# --------------------------------------------------------------------------
# Backups
# --------------------------------------------------------------------------
BACKUP_RE = re.compile(r"^gm_financas_(\d{8})_(\d{6})_([a-z-]+)\.db$")
KEEP_BACKUPS = 60


def make_backup(reason="manual") -> Path | None:
    """Backup do arquivo SQLite. No PostgreSQL/Supabase não se aplica (use a exportação JSON)."""
    cfg = current_app.config
    if cfg.get("DATABASE_URL"):
        return None
    folder = Path(cfg["BACKUP_DIR"])
    folder.mkdir(parents=True, exist_ok=True)
    stamp = now_local().strftime("%Y%m%d_%H%M%S")
    path = folder / f"gm_financas_{stamp}_{reason}.db"
    src, dst = sqlite3.connect(cfg["DATABASE"]), sqlite3.connect(str(path))
    try:
        src.backup(dst)
    finally:
        dst.close()
        src.close()
    try:
        os.chmod(path, 0o600)
    except OSError:
        pass
    files = sorted((p for p in folder.iterdir() if BACKUP_RE.match(p.name)), reverse=True)
    for old in files[KEEP_BACKUPS:]:
        try:
            old.unlink()
        except OSError:
            pass
    return path


def list_backups():
    folder = Path(current_app.config["BACKUP_DIR"])
    out = []
    if using_pg():
        return out
    if folder.exists():
        for p in sorted(folder.iterdir(), reverse=True):
            m = BACKUP_RE.match(p.name)
            if m:
                ts = datetime.strptime(m.group(1) + m.group(2), "%Y%m%d%H%M%S")
                out.append({"name": p.name, "size": p.stat().st_size,
                            "when": ts.strftime("%d/%m/%Y %H:%M"), "kind": m.group(3)})
    return out


def maybe_daily_backup():
    if using_pg():
        return
    day = today().isoformat()
    state = current_app.extensions.setdefault("gm_state", {})
    if state.get("backup_day") == day:
        return
    state["backup_day"] = day
    stamp = now_local().strftime("%Y%m%d")
    if not any(b["name"].startswith(f"gm_financas_{stamp}_") and b["kind"] == "auto"
               for b in list_backups()):
        try:
            make_backup("auto")
        except Exception:                       # backup nunca derruba a requisição
            current_app.logger.exception("Falha no backup automático")


# --------------------------------------------------------------------------
# Regras de negócio
# --------------------------------------------------------------------------
DEBTOR_SQL = """
SELECT d.*, COALESCE(p.paid, 0) AS paid_cents, COALESCE(p.cnt, 0) AS pay_count,
       p.last_date AS last_payment_date
  FROM debtors d
  LEFT JOIN (SELECT debtor_id, CAST(SUM(amount_cents) AS BIGINT) AS paid, COUNT(*) AS cnt,
                    MAX(paid_date) AS last_date
               FROM payments GROUP BY debtor_id) p ON p.debtor_id = d.id
"""


def decorate(row, ref: date | None = None) -> dict:
    ref = ref or today()
    d = dict(row)
    total, paid = d["total_cents"], d["paid_cents"]
    d["remaining_cents"] = total - paid
    d["pct"] = min(100.0, round(paid * 100 / total, 1)) if total else 0.0
    if d["remaining_cents"] <= 0:
        d["status"] = "quitado"
    elif paid > 0:
        d["status"] = "parcial"
    else:
        d["status"] = "aberto"
    delta = (date.fromisoformat(d["due_date"]) - ref).days
    d["overdue"] = d["remaining_cents"] > 0 and delta < 0
    d["days_to_due"] = delta
    if d["status"] == "quitado":
        d["due_label"], d["due_tone"] = "Quitado", "ok"
    elif delta < 0:
        n = -delta
        d["due_label"], d["due_tone"] = f"Atrasado há {n} dia{'s' if n != 1 else ''}", "late"
    elif delta == 0:
        d["due_label"], d["due_tone"] = "Vence hoje", "warn"
    elif delta == 1:
        d["due_label"], d["due_tone"] = "Vence amanhã", "warn"
    else:
        d["due_label"], d["due_tone"] = f"Vence em {delta} dias", ("warn" if delta <= 7 else "")
    return d


def all_debtors(db):
    ref = today()
    return [decorate(r, ref) for r in db.execute(DEBTOR_SQL + " ORDER BY lower(d.name), d.id")]


def get_debtor(db, did):
    row = db.execute(DEBTOR_SQL + " WHERE d.id = ?", (did,)).fetchone()
    return decorate(row) if row else None


def summarize(debtors):
    total = sum(d["total_cents"] for d in debtors)
    paid = sum(d["paid_cents"] for d in debtors)
    pending = total - paid
    return {
        "total": total, "paid": paid, "pending": pending,
        "people_owing": sum(1 for d in debtors if d["remaining_cents"] > 0),
        "quitadas": sum(1 for d in debtors if d["status"] == "quitado"),
        "overdue_count": sum(1 for d in debtors if d["overdue"]),
        "overdue_cents": sum(d["remaining_cents"] for d in debtors if d["overdue"]),
        "count": len(debtors),
        "pct": round(paid * 100 / total, 1) if total else 0.0,
    }


def monthly_series(db, d_from: date, d_to: date):
    rows = db.execute(
        "SELECT substr(paid_date,1,7) AS ym, CAST(SUM(amount_cents) AS BIGINT) AS total, COUNT(*) AS n "
        "FROM payments WHERE paid_date >= ? AND paid_date <= ? GROUP BY ym",
        (d_from.isoformat(), d_to.isoformat())).fetchall()
    by = {r["ym"]: r for r in rows}
    out = []
    for ym in month_keys(d_from, d_to):
        r = by.get(ym)
        out.append({"key": ym, "label": month_label(ym), "label_y": month_label(ym, with_year=True),
                    "full": month_label(ym, full=True),
                    "cents": int(r["total"]) if r else 0, "count": int(r["n"]) if r else 0})
    return out


PAYMENTS_SQL = """
SELECT * FROM (
  SELECT p.id, p.debtor_id, p.amount_cents, p.paid_date, p.method, p.notes, p.created_at,
         p.updated_at, d.name, d.total_cents,
         CAST(d.total_cents - SUM(p.amount_cents) OVER (PARTITION BY p.debtor_id
                ORDER BY p.paid_date, p.id) AS BIGINT) AS balance_after_cents,
         CAST(d.total_cents - SUM(p.amount_cents) OVER (PARTITION BY p.debtor_id) AS BIGINT) AS debtor_remaining_cents
    FROM payments p JOIN debtors d ON d.id = p.debtor_id
) AS pay_q
"""


def like_escape(s: str) -> str:
    return s.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")


def query_payments(db, q="", method="", d_from="", d_to="", debtor_id=None,
                   limit=None, offset=0):
    where, params = [], []
    if q:
        where.append(norm_expr(db, "name") + " LIKE ? ESCAPE '\\'")
        params.append(f"%{like_escape(normalize(q))}%")
    if method in METHODS:
        where.append("method = ?")
        params.append(method)
    if d_from:
        where.append("paid_date >= ?")
        params.append(d_from)
    if d_to:
        where.append("paid_date <= ?")
        params.append(d_to)
    if debtor_id:
        where.append("debtor_id = ?")
        params.append(debtor_id)
    clause = (" WHERE " + " AND ".join(where)) if where else ""
    totals = db.execute(f"SELECT COUNT(*) AS n, COALESCE(CAST(SUM(amount_cents) AS BIGINT),0) AS s FROM ({PAYMENTS_SQL}) AS pq{clause}",
                        params).fetchone()
    sql = f"{PAYMENTS_SQL}{clause} ORDER BY paid_date DESC, id DESC"
    if limit:
        sql += " LIMIT ? OFFSET ?"
        params = params + [limit, offset]
    return db.execute(sql, params).fetchall(), totals["n"], totals["s"]


def optional_date(s):
    s = (s or "").strip()
    if not s:
        return ""
    try:
        return parse_date(s).isoformat()
    except ValueError:
        return ""


def paginate(total, page, per):
    pages = max(1, (total + per - 1) // per)
    page = min(max(1, page), pages)
    return {"page": page, "pages": pages, "per": per, "total": total,
            "offset": (page - 1) * per}


# --------------------------------------------------------------------------
# Validação de formulários
# --------------------------------------------------------------------------
def validate_debtor_form(form):
    errors = {}
    name = clean(form.get("name"))
    contact = clean(form.get("contact"))
    description = clean(form.get("description"), multiline=True)
    notes = clean(form.get("notes"), multiline=True)

    if len(name) < 2:
        errors["name"] = "Informe o nome completo."
    elif len(name) > 120:
        errors["name"] = "O nome pode ter no máximo 120 caracteres."
    if len(contact) > 120:
        errors["contact"] = "O contato pode ter no máximo 120 caracteres."
    if len(description) > 300:
        errors["description"] = "A descrição pode ter no máximo 300 caracteres."
    if len(notes) > 2000:
        errors["notes"] = "As observações podem ter no máximo 2000 caracteres."

    total = None
    try:
        total = parse_money(form.get("total"))
        if total <= 0:
            errors["total"] = "O valor da dívida deve ser maior que zero."
        elif total > MAX_CENTS:
            errors["total"] = "Valor acima do limite permitido."
    except ValueError:
        errors["total"] = "Informe um valor válido, por exemplo 10.000,00."

    created = due = None
    try:
        created = parse_date(form.get("created_date"))
    except ValueError:
        errors["created_date"] = "Informe uma data válida."
    try:
        due = parse_date(form.get("due_date"))
    except ValueError:
        errors["due_date"] = "Informe uma data de vencimento válida."
    if created and due and due < created:
        errors["due_date"] = "O vencimento não pode ser antes da data da dívida."

    data = {"name": name, "contact": contact or None, "total_cents": total,
            "created_date": created.isoformat() if created else None,
            "due_date": due.isoformat() if due else None,
            "description": description or None, "notes": notes or None}
    return data, errors


def validate_payment_form(form):
    errors = {}
    amount = None
    try:
        amount = parse_money(form.get("amount"))
        if amount <= 0:
            errors["amount"] = "O valor do pagamento deve ser maior que zero."
        elif amount > MAX_CENTS:
            errors["amount"] = "Valor acima do limite permitido."
    except ValueError:
        errors["amount"] = "Informe um valor válido, por exemplo 2.000,00."

    paid = None
    try:
        paid = parse_date(form.get("paid_date"))
        if paid > today():
            errors["paid_date"] = "A data do pagamento não pode ser futura."
    except ValueError:
        errors["paid_date"] = "Informe uma data válida."

    method = clean(form.get("method"))
    if method not in METHODS:
        errors["method"] = "Escolha a forma de pagamento."
    notes = clean(form.get("notes"), multiline=True)
    if len(notes) > 1000:
        errors["notes"] = "A observação pode ter no máximo 1000 caracteres."

    data = {"amount_cents": amount, "paid_date": paid.isoformat() if paid else None,
            "method": method, "notes": notes or None}
    return data, errors


def validate_expense_form(form):
    errors = {}
    description = clean(form.get("description"))
    if not description:
        errors["description"] = "Diga com o que você gastou."
    elif len(description) > 120:
        errors["description"] = "Use no máximo 120 caracteres."
    amount = None
    try:
        amount = parse_money(form.get("amount"))
        if amount <= 0:
            errors["amount"] = "O valor deve ser maior que zero."
        elif amount > MAX_CENTS:
            errors["amount"] = "Valor acima do limite permitido."
    except ValueError:
        errors["amount"] = "Informe um valor válido, por exemplo 89,90."
    spent = None
    try:
        spent = parse_date(form.get("spent_date"))
        if spent > today() + timedelta(days=366):
            errors["spent_date"] = "Data muito distante no futuro."
    except ValueError:
        errors["spent_date"] = "Informe uma data válida."
    category = clean(form.get("category"))
    if category not in EXPENSE_CATEGORIES:
        errors["category"] = "Escolha uma categoria."
    method = clean(form.get("method"))
    if method not in EXPENSE_METHODS:
        errors["method"] = "Escolha a forma de pagamento."
    card = clean(form.get("card"))
    if len(card) > 40:
        errors["card"] = "Use no máximo 40 caracteres."
    notes = clean(form.get("notes"), multiline=True)
    if len(notes) > 1000:
        errors["notes"] = "A observação pode ter no máximo 1000 caracteres."
    data = {"description": description, "amount_cents": amount,
            "spent_date": spent.isoformat() if spent else None, "category": category, "method": method,
            "card": card if method.startswith("Cartão") and card else None, "notes": notes or None}
    return data, errors


def month_bounds(ym):
    """'2026-12' -> ('2026-12-01', '2027-01-01'); mês inválido -> mês atual."""
    try:
        y, m = (int(x) for x in ym.split("-"))
        first = date(y, m, 1)
    except (ValueError, AttributeError):
        first = today().replace(day=1)
    nxt = date(first.year + (first.month == 12), first.month % 12 + 1, 1)
    prev = date(first.year - (first.month == 1), (first.month - 2) % 12 + 1, 1)
    return first, nxt, prev


def expense_summary(db, first: date, nxt: date):
    """Totais do mês: geral, por categoria e por forma de pagamento (valores inteiros em centavos)."""
    f, n = first.isoformat(), nxt.isoformat()

    def one(sql):
        return db.execute(sql, (f, n)).fetchall()
    total = db.execute("SELECT COALESCE(CAST(SUM(amount_cents) AS BIGINT),0), COUNT(*) FROM expenses "
                       "WHERE spent_date >= ? AND spent_date < ?", (f, n)).fetchone()
    cats = one("SELECT category AS k, CAST(SUM(amount_cents) AS BIGINT) AS cents, COUNT(*) AS n FROM expenses "
               "WHERE spent_date >= ? AND spent_date < ? GROUP BY category ORDER BY cents DESC, category")
    meths = one("SELECT method AS k, CAST(SUM(amount_cents) AS BIGINT) AS cents, COUNT(*) AS n FROM expenses "
                "WHERE spent_date >= ? AND spent_date < ? GROUP BY method ORDER BY cents DESC, method")
    return {"total": int(total[0]), "count": int(total[1]),
            "cats": [dict(r) for r in cats], "methods": [dict(r) for r in meths]}


def validate_new_password(password, confirm):
    if len(password) < MIN_PASSWORD:
        return f"A nova senha precisa ter pelo menos {MIN_PASSWORD} caracteres."
    if not re.search(r"[A-Za-z]", password) or not re.search(r"\d", password):
        return "Use letras e números na nova senha."
    if password != confirm:
        return "A confirmação não é igual à nova senha."
    return None


# --------------------------------------------------------------------------
# Auditoria (leitura)
# --------------------------------------------------------------------------
FIELD_LABELS = {
    "name": "Nome", "contact": "Contato", "total_cents": "Valor da dívida",
    "created_date": "Data da dívida", "due_date": "Vencimento",
    "description": "Descrição", "notes": "Observações",
    "amount_cents": "Valor", "paid_date": "Data do pagamento", "method": "Forma de pagamento",
}


def _fmt_field(key, value):
    if value in (None, ""):
        return "—"
    if key in ("total_cents", "amount_cents"):
        return brl(value)
    if key in ("created_date", "due_date", "paid_date"):
        return date_br(value)
    return str(value)


def audit_changes(row):
    if row["action"] != "editar":
        return []
    try:
        before = json.loads(row["before_json"] or "{}")
        after = json.loads(row["after_json"] or "{}")
    except ValueError:
        return []
    out = []
    for key, label in FIELD_LABELS.items():
        if (key in before or key in after) and before.get(key) != after.get(key):
            out.append({"label": label, "old": _fmt_field(key, before.get(key)),
                        "new": _fmt_field(key, after.get(key))})
    return out


def decorate_audit(rows):
    return [dict(r, changes=audit_changes(r)) for r in rows]


# --------------------------------------------------------------------------
# Relatórios (dados + exportações)
# --------------------------------------------------------------------------
def build_report(db, d_from: date, d_to: date):
    debtors = all_debtors(db)
    receipts, n_receipts, period_total = query_payments(
        db, d_from=d_from.isoformat(), d_to=d_to.isoformat())
    open_debtors = [d for d in debtors if d["remaining_cents"] > 0]
    quitadas = [d for d in debtors if d["status"] == "quitado"]
    quitadas.sort(key=lambda d: d["last_payment_date"] or "", reverse=True)
    return {
        "from": d_from, "to": d_to, "generated": now_local(),
        "totals": summarize(debtors),
        "period_total": period_total, "period_count": n_receipts,
        "monthly": monthly_series(db, d_from, d_to),
        "top_debtors": sorted(open_debtors, key=lambda d: d["remaining_cents"], reverse=True)[:10],
        "quitadas": quitadas,
        "receipts": [dict(r) for r in receipts],
        "debtors": debtors,
    }


def report_range():
    t = today()
    default_from = date(t.year - 1 if t.month < 12 else t.year, (t.month % 12) + 1, 1)
    d_from = default_from
    d_to = t
    f = optional_date(request.args.get("de"))
    e = optional_date(request.args.get("ate"))
    if f:
        d_from = date.fromisoformat(f)
    if e:
        d_to = date.fromisoformat(e)
    if d_from > d_to:
        d_from, d_to = d_to, d_from
    # limita o intervalo mensal a 36 meses
    if len(month_keys(d_from, d_to)) > 36:
        y, m = d_to.year - 3, d_to.month
        d_from = date(y, m, 1)
    return d_from, d_to


def build_pdf(rep) -> bytes:
    from reportlab.graphics.charts.barcharts import VerticalBarChart
    from reportlab.graphics.shapes import Drawing
    from reportlab.lib import colors
    from reportlab.lib.pagesizes import A4
    from reportlab.lib.styles import ParagraphStyle
    from reportlab.lib.units import mm
    from reportlab.platypus import (KeepTogether, Paragraph, SimpleDocTemplate,
                                    Spacer, Table, TableStyle)

    GOLD = colors.HexColor("#B8922F")
    GOLD_L = colors.HexColor("#F3D97F")
    INK = colors.HexColor("#111114")
    MUTED = colors.HexColor("#6b675e")
    LINE = colors.HexColor("#e6e1d3")
    SOFT = colors.HexColor("#faf6e8")
    GREEN = colors.HexColor("#2f8f63")
    RED = colors.HexColor("#c24b3d")

    base = ParagraphStyle("base", fontName="Helvetica", fontSize=9, leading=12, textColor=INK)
    small = ParagraphStyle("small", parent=base, fontSize=8, textColor=MUTED)
    h2 = ParagraphStyle("h2", parent=base, fontName="Helvetica-Bold", fontSize=12.5, leading=16,
                        textColor=INK, spaceBefore=14, spaceAfter=6)
    kpi_l = ParagraphStyle("kpil", parent=base, fontSize=7.5, textColor=MUTED, leading=10)
    kpi_v = ParagraphStyle("kpiv", parent=base, fontName="Helvetica-Bold", fontSize=13, leading=17)
    cell = ParagraphStyle("cell", parent=base, fontSize=8.5, leading=11)
    cell_r = ParagraphStyle("cellr", parent=cell, alignment=2)

    W = A4[0] - 32 * mm
    t = rep["totals"]
    buf = io.BytesIO()

    def page(canvas, doc):
        w, h = A4
        canvas.saveState()
        canvas.setFillColor(INK)
        canvas.rect(0, h - 22 * mm, w, 22 * mm, stroke=0, fill=1)
        canvas.setFillColor(GOLD)
        canvas.rect(0, h - 22.8 * mm, w, 0.8 * mm, stroke=0, fill=1)
        canvas.setFillColor(GOLD_L)
        canvas.setFont("Helvetica-Bold", 17)
        canvas.drawString(16 * mm, h - 14.5 * mm, "GM Finanças")
        canvas.setFillColor(colors.HexColor("#cfc9b8"))
        canvas.setFont("Helvetica", 8.5)
        canvas.drawRightString(w - 16 * mm, h - 14 * mm,
                               f"Relatório financeiro  ·  {date_br(rep['from'])} a {date_br(rep['to'])}")
        canvas.setFillColor(MUTED)
        canvas.setFont("Helvetica", 7.5)
        canvas.drawString(16 * mm, 9 * mm, f"Gerado em {rep['generated'].strftime('%d/%m/%Y %H:%M')}  ·  Documento confidencial")
        canvas.drawRightString(w - 16 * mm, 9 * mm, f"Página {doc.page}")
        canvas.restoreState()

    def table(data, widths, header=True, align_right=()):
        tb = Table(data, colWidths=widths, repeatRows=1 if header else 0)
        style = [
            ("FONT", (0, 0), (-1, -1), "Helvetica", 8.5),
            ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
            ("LINEBELOW", (0, 0), (-1, -1), 0.4, LINE),
            ("TOPPADDING", (0, 0), (-1, -1), 4.5), ("BOTTOMPADDING", (0, 0), (-1, -1), 4.5),
            ("LEFTPADDING", (0, 0), (-1, -1), 5), ("RIGHTPADDING", (0, 0), (-1, -1), 5),
        ]
        if header:
            style += [("BACKGROUND", (0, 0), (-1, 0), INK), ("TEXTCOLOR", (0, 0), (-1, 0), GOLD_L),
                      ("FONT", (0, 0), (-1, 0), "Helvetica-Bold", 8)]
            for i in range(1, len(data)):
                if i % 2 == 0:
                    style.append(("BACKGROUND", (0, i), (-1, i), SOFT))
        for c in align_right:
            style.append(("ALIGN", (c, 0), (c, -1), "RIGHT"))
        tb.setStyle(TableStyle(style))
        return tb

    def P(text, st=cell):
        return Paragraph(str(text).replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;"), st)

    story = [Spacer(1, 2 * mm)]

    # KPIs
    def kpi(label, value, color=INK):
        v = ParagraphStyle("v", parent=kpi_v, textColor=color)
        return [Paragraph(label.upper(), kpi_l), Paragraph(value, v)]

    kp = Table([[kpi("Total a receber", brl(t["total"])), kpi("Já recebido", brl(t["paid"]), GREEN),
                 kpi("Saldo pendente", brl(t["pending"]), GOLD), kpi("Em atraso", brl(t["overdue_cents"]), RED)]],
               colWidths=[W / 4] * 4)
    kp.setStyle(TableStyle([("BOX", (0, 0), (-1, -1), 0.6, LINE), ("INNERGRID", (0, 0), (-1, -1), 0.6, LINE),
                            ("BACKGROUND", (0, 0), (-1, -1), SOFT), ("TOPPADDING", (0, 0), (-1, -1), 9),
                            ("BOTTOMPADDING", (0, 0), (-1, -1), 9), ("LEFTPADDING", (0, 0), (-1, -1), 9)]))
    story.append(kp)
    story.append(Spacer(1, 3 * mm))
    story.append(Paragraph(
        f"{t['people_owing']} pessoa(s) com saldo em aberto  ·  {t['quitadas']} dívida(s) quitada(s)  ·  "
        f"{t['overdue_count']} em atraso  ·  Recebido no período: <b>{brl(rep['period_total'])}</b> "
        f"({rep['period_count']} pagamento(s))", small))

    # Recebido por mês (gráfico + tabela)
    story.append(Paragraph("Total recebido por mês", h2))
    monthly = rep["monthly"]
    vals = [m["cents"] / 100 for m in monthly]
    drawing = Drawing(W, 150)
    bc = VerticalBarChart()
    bc.x, bc.y, bc.width, bc.height = 48, 22, W - 60, 118
    bc.data = [vals or [0]]
    bc.categoryAxis.categoryNames = [m["label_y"] for m in monthly] or [""]
    bc.categoryAxis.labels.fontName = "Helvetica"
    bc.categoryAxis.labels.fontSize = 7
    bc.categoryAxis.strokeColor = LINE
    bc.valueAxis.valueMin = 0
    bc.valueAxis.valueMax = max(max(vals or [0]) * 1.15, 1)
    bc.valueAxis.labels.fontName = "Helvetica"
    bc.valueAxis.labels.fontSize = 7
    bc.valueAxis.gridStrokeColor = LINE
    bc.valueAxis.visibleGrid = True
    bc.valueAxis.strokeColor = LINE
    bc.valueAxis.labelTextFormat = lambda v: f"{v:,.0f}".replace(",", ".")
    bc.bars[0].fillColor = GOLD
    bc.bars[0].strokeColor = None
    bc.barWidth = 10
    bc.groupSpacing = 6
    drawing.add(bc)
    story.append(drawing)
    rows = [["Mês", "Pagamentos", "Total recebido"]]
    for m in monthly:
        rows.append([m["full"].capitalize(), str(m["count"]), brl(m["cents"])])
    rows.append(["Total no período", str(rep["period_count"]), brl(rep["period_total"])])
    tb = table(rows, [W * 0.5, W * 0.2, W * 0.3], align_right=(1, 2))
    tb.setStyle(TableStyle([("FONT", (0, -1), (-1, -1), "Helvetica-Bold", 8.5),
                            ("BACKGROUND", (0, -1), (-1, -1), SOFT)]))
    story.append(tb)

    # Maiores devedores
    story.append(Paragraph("Pessoas que mais devem", h2))
    if rep["top_debtors"]:
        rows = [["Nome", "Valor original", "Recebido", "Saldo restante", "Vencimento"]]
        for d in rep["top_debtors"]:
            rows.append([P(d["name"]), P(brl(d["total_cents"]), cell_r), P(brl(d["paid_cents"]), cell_r),
                         P(brl(d["remaining_cents"]), cell_r), P(date_br(d["due_date"]))])
        story.append(table(rows, [W * .31, W * .19, W * .17, W * .19, W * .14], align_right=(1, 2, 3)))
    else:
        story.append(Paragraph("Nenhum saldo pendente.", small))

    # Quitadas
    story.append(Paragraph("Dívidas quitadas", h2))
    if rep["quitadas"]:
        rows = [["Nome", "Valor original", "Quitada em"]]
        for d in rep["quitadas"]:
            rows.append([P(d["name"]), P(brl(d["total_cents"]), cell_r), P(date_br(d["last_payment_date"]))])
        story.append(table(rows, [W * .5, W * .25, W * .25], align_right=(1,)))
    else:
        story.append(Paragraph("Nenhuma dívida quitada até o momento.", small))

    # Histórico de recebimentos
    story.append(Paragraph("Histórico de recebimentos no período", h2))
    if rep["receipts"]:
        rows = [["Data", "Pessoa", "Forma", "Valor pago", "Saldo após"]]
        for r in rep["receipts"]:
            rows.append([P(date_br(r["paid_date"])), P(r["name"]), P(r["method"]),
                         P(brl(r["amount_cents"]), cell_r), P(brl(r["balance_after_cents"]), cell_r)])
        story.append(table(rows, [W * .14, W * .36, W * .16, W * .17, W * .17], align_right=(3, 4)))
    else:
        story.append(Paragraph("Nenhum pagamento no período selecionado.", small))

    doc = SimpleDocTemplate(buf, pagesize=A4, leftMargin=16 * mm, rightMargin=16 * mm,
                            topMargin=30 * mm, bottomMargin=18 * mm,
                            title="GM Finanças — Relatório", author="GM Finanças")
    doc.build(story, onFirstPage=page, onLaterPages=page)
    return buf.getvalue()


def build_xlsx(rep) -> bytes:
    from openpyxl import Workbook
    from openpyxl.chart import BarChart, Reference
    from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
    from openpyxl.utils import get_column_letter

    BLACK, GOLD, GOLD_L = "111114", "B8922F", "F3D97F"
    money_fmt = '"R$" #,##0.00'
    head_fill = PatternFill("solid", fgColor=BLACK)
    head_font = Font(bold=True, color=GOLD_L, name="Calibri", size=11)
    thin = Side(style="thin", color="E6E1D3")
    wb = Workbook()

    def put(ws, row, col, value, fmt=None, bold=False, align=None):
        c = ws.cell(row=row, column=col)
        if isinstance(value, str):
            c.value = value
            c.data_type = "s"             # nunca interpretar texto como fórmula
        else:
            c.value = value
        if fmt:
            c.number_format = fmt
        if bold:
            c.font = Font(bold=True)
        if align:
            c.alignment = Alignment(horizontal=align)
        return c

    def sheet_table(ws, start, headers, rows, kinds, widths):
        for j, h in enumerate(headers, 1):
            c = put(ws, start, j, h)
            c.fill, c.font = head_fill, head_font
            c.alignment = Alignment(horizontal="center" if kinds[j - 1] != "text" else "left", vertical="center")
        for i, r in enumerate(rows, start + 1):
            for j, v in enumerate(r, 1):
                k = kinds[j - 1]
                if k == "money":
                    put(ws, i, j, (v or 0) / 100, money_fmt)
                elif k == "date":
                    put(ws, i, j, date.fromisoformat(v[:10]) if v else None, "DD/MM/YYYY", align="center")
                elif k == "int":
                    put(ws, i, j, v, "0", align="center")
                else:
                    put(ws, i, j, v if v is not None else "")
                ws.cell(row=i, column=j).border = Border(bottom=thin)
        for j, w in enumerate(widths, 1):
            ws.column_dimensions[get_column_letter(j)].width = w
        ws.freeze_panes = ws.cell(row=start + 1, column=1)
        if rows:
            ws.auto_filter.ref = f"A{start}:{get_column_letter(len(headers))}{start + len(rows)}"
        return start + len(rows)

    t = rep["totals"]
    # Resumo
    ws = wb.active
    ws.title = "Resumo"
    ws.sheet_view.showGridLines = False
    ws["A1"] = "GM Finanças — Relatório financeiro"
    ws["A1"].font = Font(bold=True, size=18, color=GOLD)
    ws["A2"] = f"Período: {date_br(rep['from'])} a {date_br(rep['to'])}  ·  Gerado em {rep['generated'].strftime('%d/%m/%Y %H:%M')}"
    ws["A2"].font = Font(color="6B675E")
    items = [("Total geral a receber", t["total"], "money"), ("Total já recebido", t["paid"], "money"),
             ("Saldo pendente", t["pending"], "money"), ("Pendente em atraso", t["overdue_cents"], "money"),
             ("Recebido no período", rep["period_total"], "money"),
             ("Pagamentos no período", rep["period_count"], "int"),
             ("Pessoas com saldo em aberto", t["people_owing"], "int"),
             ("Dívidas quitadas", t["quitadas"], "int"), ("Dívidas em atraso", t["overdue_count"], "int")]
    for i, (label, val, kind) in enumerate(items, 4):
        c = put(ws, i, 1, label)
        c.font = Font(bold=True)
        c.border = Border(bottom=thin)
        v = put(ws, i, 2, val / 100 if kind == "money" else val, money_fmt if kind == "money" else "0", align="right")
        v.border = Border(bottom=thin)
    ws.column_dimensions["A"].width = 34
    ws.column_dimensions["B"].width = 22

    # Por mês
    ws = wb.create_sheet("Recebido por mês")
    end = sheet_table(ws, 1, ["Mês", "Pagamentos", "Total recebido"],
                      [[m["full"].capitalize(), m["count"], m["cents"]] for m in rep["monthly"]],
                      ["text", "int", "money"], [26, 14, 20])
    put(ws, end + 1, 1, "Total no período", bold=True)
    put(ws, end + 1, 2, rep["period_count"], "0", bold=True, align="center")
    put(ws, end + 1, 3, rep["period_total"] / 100, money_fmt, bold=True)
    if rep["monthly"]:
        ch = BarChart()
        ch.type, ch.title, ch.legend = "col", "Recebido por mês", None
        ch.y_axis.title = "R$"
        ch.add_data(Reference(ws, min_col=3, min_row=1, max_row=end), titles_from_data=True)
        ch.set_categories(Reference(ws, min_col=1, min_row=2, max_row=end))
        ch.series[0].graphicalProperties.solidFill = GOLD
        ch.height, ch.width = 8.5, 20
        ws.add_chart(ch, "E2")

    # Maiores devedores
    ws = wb.create_sheet("Maiores devedores")
    sheet_table(ws, 1, ["Nome", "Valor original", "Recebido", "Saldo restante", "Vencimento"],
                [[d["name"], d["total_cents"], d["paid_cents"], d["remaining_cents"], d["due_date"]]
                 for d in rep["top_debtors"]],
                ["text", "money", "money", "money", "date"], [32, 18, 18, 18, 16])

    # Quitadas
    ws = wb.create_sheet("Quitadas")
    sheet_table(ws, 1, ["Nome", "Valor original", "Quitada em"],
                [[d["name"], d["total_cents"], d["last_payment_date"]] for d in rep["quitadas"]],
                ["text", "money", "date"], [32, 18, 16])

    # Recebimentos
    ws = wb.create_sheet("Recebimentos")
    sheet_table(ws, 1, ["Data", "Pessoa", "Forma", "Valor pago", "Saldo após", "Observação"],
                [[r["paid_date"], r["name"], r["method"], r["amount_cents"], r["balance_after_cents"], r["notes"] or ""]
                 for r in rep["receipts"]],
                ["date", "text", "text", "money", "money", "text"], [14, 32, 16, 18, 18, 40])

    # Todos
    ws = wb.create_sheet("Todos os devedores")
    labels = {"aberto": "Em aberto", "parcial": "Pagamento parcial", "quitado": "Quitado"}
    sheet_table(ws, 1, ["Nome", "Contato", "Valor original", "Recebido", "Saldo restante", "Criada em",
                        "Vencimento", "Situação", "Atrasada"],
                [[d["name"], d["contact"] or "", d["total_cents"], d["paid_cents"], d["remaining_cents"],
                  d["created_date"], d["due_date"], labels[d["status"]], "Sim" if d["overdue"] else "Não"]
                 for d in rep["debtors"]],
                ["text", "text", "money", "money", "money", "date", "date", "text", "text"],
                [32, 22, 18, 18, 18, 14, 14, 20, 12])

    out = io.BytesIO()
    wb.save(out)
    return out.getvalue()


# --------------------------------------------------------------------------
# Recuperação de senha
# --------------------------------------------------------------------------
def deliver_reset_link(email: str, link: str) -> str:
    host = os.environ.get("GM_SMTP_HOST")
    if host:
        try:
            msg = EmailMessage()
            msg["Subject"] = "GM Finanças — redefinição de senha"
            msg["From"] = os.environ.get("GM_SMTP_FROM", os.environ.get("GM_SMTP_USER", "no-reply@localhost"))
            msg["To"] = email
            msg.set_content(
                "Você pediu para redefinir a senha do GM Finanças.\n\n"
                f"Abra o link abaixo (válido por 30 minutos):\n{link}\n\n"
                "Se não foi você, ignore esta mensagem.")
            port = int(os.environ.get("GM_SMTP_PORT", "587"))
            if os.environ.get("GM_SMTP_SSL") == "1":
                server = smtplib.SMTP_SSL(host, port, timeout=15)
            else:
                server = smtplib.SMTP(host, port, timeout=15)
                server.starttls()
            with server:
                if os.environ.get("GM_SMTP_USER"):
                    server.login(os.environ["GM_SMTP_USER"], os.environ.get("GM_SMTP_PASSWORD", ""))
                server.send_message(msg)
            return "email"
        except Exception:
            current_app.logger.exception("Falha ao enviar e-mail de recuperação")
    log = Path(current_app.config["RESET_LOG"])
    log.parent.mkdir(parents=True, exist_ok=True)
    with open(log, "a", encoding="utf-8") as fh:
        fh.write(f"{iso_now()}  {email}  {link}\n")
    try:
        os.chmod(log, 0o600)
    except OSError:
        pass
    print(f"[GM Finanças] Link de recuperação de senha (válido por 30 min): {link}", flush=True)
    return "arquivo"


# --------------------------------------------------------------------------
# Fábrica da aplicação
# --------------------------------------------------------------------------
def load_secret(data_dir: Path) -> str:
    env = os.environ.get("GM_SECRET_KEY")
    if env:
        return env
    f = data_dir / "secret.key"
    if f.exists():
        return f.read_text().strip()
    key = secrets.token_hex(32)
    f.write_text(key)
    try:
        os.chmod(f, 0o600)
    except OSError:
        pass
    return key


def has_admin(db) -> bool:
    return db.execute("SELECT COUNT(*) AS n FROM users").fetchone()["n"] > 0


def create_app(config: dict | None = None) -> Flask:
    app = Flask(__name__)
    cfg = {
        "DATA_DIR": os.environ.get("GM_DATA_DIR", str(BASE_DIR / "data")),
        "TIMEZONE": os.environ.get("GM_TZ", "America/Sao_Paulo"),
        "SESSION_COOKIE_HTTPONLY": True,
        "SESSION_COOKIE_SAMESITE": "Lax",
        "SESSION_COOKIE_SECURE": os.environ.get("GM_HTTPS", "0") == "1",
        "SESSION_COOKIE_NAME": "gm_session",
        "PERMANENT_SESSION_LIFETIME": timedelta(hours=4),
        "MAX_CONTENT_LENGTH": 1024 * 1024,
        "JSON_AS_ASCII": False,
        "BASE_URL": os.environ.get("GM_BASE_URL", ""),
        # PostgreSQL (Supabase). Sem DATABASE_URL o sistema usa um arquivo SQLite local.
        "DATABASE_URL": os.environ.get("DATABASE_URL") or os.environ.get("GM_DATABASE_URL") or None,
        # Código opcional exigido na tela /setup (recomendado em sites públicos).
        "SETUP_CODE": os.environ.get("GM_SETUP_CODE") or None,
    }
    if config:
        cfg.update(config)
    data_dir = Path(cfg["DATA_DIR"])
    data_dir.mkdir(parents=True, exist_ok=True)
    cfg.setdefault("DATABASE", str(data_dir / "gm_financas.db"))
    cfg.setdefault("BACKUP_DIR", str(data_dir / "backups"))
    cfg.setdefault("RESET_LOG", str(data_dir / "links_recuperacao.log"))
    if not cfg.get("SECRET_KEY"):
        if cfg.get("DATABASE_URL") and not os.environ.get("GM_SECRET_KEY"):
            print("[GM Finanças] AVISO: defina GM_SECRET_KEY; sem ela as sessões se perdem a cada reinício.", flush=True)
        cfg["SECRET_KEY"] = load_secret(data_dir)
    app.config.update(cfg)
    app.config["DUMMY_HASH"] = generate_password_hash(secrets.token_hex(8))
    init_db(app.config)

    if os.environ.get("GM_TRUST_PROXY") == "1":
        from werkzeug.middleware.proxy_fix import ProxyFix
        app.wsgi_app = ProxyFix(app.wsgi_app, x_for=1, x_proto=1, x_host=1)

    # ---- filtros / globais de template ------------------------------------
    app.jinja_env.filters.update({
        "brl": brl, "brl_input": brl_input, "date_br": date_br, "datetime_br": datetime_br,
        "initials": initials,
    })
    app.jinja_env.globals.update(icon=icon, METHODS=METHODS, EXPENSE_METHODS=EXPENSE_METHODS,
                                 EXPENSE_CATEGORIES=EXPENSE_CATEGORIES)

    @app.context_processor
    def inject():
        css = BASE_DIR / "static" / "css" / "app.css"
        js = BASE_DIR / "static" / "js" / "app.js"
        v = int(max(css.stat().st_mtime, js.stat().st_mtime)) if css.exists() and js.exists() else 1
        return {"csrf_token": lambda: session.setdefault("csrf", secrets.token_urlsafe(32)),
                "asset_v": v, "today_iso": today().isoformat(),
                "current_email": session.get("email"), "pg": using_pg(),
                "whatsapp_link": whatsapp_link}

    # ---- guarda global: login + CSRF + cabeçalhos -------------------------
    @app.before_request
    def guard():
        ep = request.endpoint
        if ep is None:
            return None
        session.setdefault("csrf", secrets.token_urlsafe(32))
        if ep not in PUBLIC_ENDPOINTS:
            user = None
            if session.get("uid"):
                user = get_db().execute(
                    "SELECT id, email, last_login FROM users WHERE id = ?", (session["uid"],)).fetchone()
            if not user:
                session.clear()
                if wants_json():
                    return jsonify(ok=False, message="Sua sessão expirou. Entre novamente.",
                                   login=url_for("login")), 401
                nxt = request.full_path.rstrip("?") if request.method == "GET" else None
                return redirect(url_for("login", next=nxt) if nxt else url_for("login"))
            g.user = user
            maybe_daily_backup()
        if request.method in ("POST", "PUT", "PATCH", "DELETE"):
            token = request.form.get("csrf_token") or request.headers.get("X-CSRF-Token", "")
            if not token or not hmac.compare_digest(token, session.get("csrf", "")):
                if wants_json():
                    return jsonify(ok=False, message="Sessão inválida. Recarregue a página e tente de novo."), 400
                flash("Sessão inválida. Tente novamente.", "error")
                return redirect(url_for("login") if "uid" not in session else url_for("dashboard"))
        return None

    @app.after_request
    def headers(resp):
        resp.headers["X-Content-Type-Options"] = "nosniff"
        resp.headers["X-Frame-Options"] = "DENY"
        resp.headers["Referrer-Policy"] = "same-origin"
        resp.headers["Permissions-Policy"] = "camera=(), microphone=(), geolocation=()"
        resp.headers["Content-Security-Policy"] = (
            "default-src 'self'; style-src 'self' 'unsafe-inline' https://fonts.googleapis.com; "
            "font-src 'self' https://fonts.gstatic.com; img-src 'self' data:; script-src 'self'; "
            "connect-src 'self'; frame-ancestors 'none'; form-action 'self'; base-uri 'self'; object-src 'none'")
        if app.config.get("SESSION_COOKIE_SECURE"):
            resp.headers["Strict-Transport-Security"] = "max-age=31536000; includeSubDomains"
        if request.endpoint != "static":
            resp.headers["Cache-Control"] = "no-store, max-age=0"
            resp.headers["Pragma"] = "no-cache"
        return resp

    @app.teardown_appcontext
    def close_db(_exc):
        db = g.pop("db", None)
        if db is not None:
            db.close()

    def respond(ok, message=None, errors=None, redirect_to=None, status=None):
        if ok and message:
            flash(message, "success")
        if wants_json():
            return jsonify(ok=ok, message=message, errors=errors or {}, redirect=redirect_to), \
                (status or (200 if ok else 422))
        if not ok:
            flash(message or "Não foi possível concluir.", "error")
            for msg in (errors or {}).values():
                flash(msg, "error")
        return redirect(redirect_to or request.referrer or url_for("dashboard"))

    # ======================================================================
    # Autenticação
    # ======================================================================
    @app.get("/")
    def index():
        return redirect(url_for("dashboard") if session.get("uid") else url_for("login"))

    @app.get("/robots.txt")
    def robots():
        return app.response_class("User-agent: *\nDisallow: /\n", mimetype="text/plain")

    @app.get("/entrar")
    def login():
        if session.get("uid"):
            return redirect(url_for("dashboard"))
        if not has_admin(get_db()):
            return redirect(url_for("setup"))
        return render_template("login.html", next=safe_next(request.args.get("next")))

    @app.post("/entrar")
    def login_post():
        db = get_db()
        email = clean(request.form.get("email")).lower()[:254]
        password = request.form.get("password", "")[:512]
        nxt = safe_next(request.form.get("next"))
        ip = request.remote_addr or "?"
        generic = "E-mail ou senha incorretos."

        def fail(msg, code=401):
            return render_template("login.html", error=msg, email=email, next=nxt), code

        if limiter.count(f"login:{ip}", 900) >= 15:
            return fail("Muitas tentativas. Aguarde alguns minutos e tente novamente.", 429)

        user = db.execute("SELECT * FROM users WHERE email = ?", (email,)).fetchone()
        now = now_local().replace(tzinfo=None)
        if user and user["locked_until"] and datetime.strptime(user["locked_until"], "%Y-%m-%d %H:%M:%S") > now:
            limiter.add(f"login:{ip}")
            return fail("Acesso temporariamente bloqueado por excesso de tentativas. Tente novamente em alguns minutos.", 429)

        if user:
            ok = check_password_hash(user["password_hash"], password)
        else:
            check_password_hash(current_app.config["DUMMY_HASH"], password)   # equaliza o tempo de resposta
            ok = False
        if not ok:
            limiter.add(f"login:{ip}")
            with transaction(db):
                if user:
                    attempts = user["failed_attempts"] + 1
                    locked = None
                    if attempts >= LOCK_AFTER:
                        locked = (now + timedelta(minutes=LOCK_MINUTES)).strftime("%Y-%m-%d %H:%M:%S")
                        attempts = 0
                    db.execute("UPDATE users SET failed_attempts=?, locked_until=? WHERE id=?",
                               (attempts, locked, user["id"]))
                audit(db, "login_falha", "sistema", "Tentativa de login malsucedida", email=email or "(vazio)")
            return fail(generic)

        with transaction(db):
            db.execute("UPDATE users SET failed_attempts=0, locked_until=NULL, last_login=? WHERE id=?",
                       (iso_now(), user["id"]))
            audit(db, "login", "sistema", "Login realizado", email=user["email"])
        limiter.reset(f"login:{ip}")
        prev_login = user["last_login"]
        session.clear()                               # evita fixação de sessão
        session["uid"] = user["id"]
        session["email"] = user["email"]
        session["csrf"] = secrets.token_urlsafe(32)
        session["prev_login"] = prev_login
        session.permanent = True
        return redirect(nxt or url_for("dashboard"))

    # ---- configuração inicial: cria o PRIMEIRO administrador e se tranca sozinha ----
    @app.get("/setup")
    def setup():
        if has_admin(get_db()):
            return redirect(url_for("login"))
        return render_template("setup.html", needs_code=bool(current_app.config.get("SETUP_CODE")))

    @app.post("/setup")
    def setup_post():
        db = get_db()
        if has_admin(db):                              # já configurado: ninguém cria outro administrador
            return redirect(url_for("login"))
        needs_code = bool(current_app.config.get("SETUP_CODE"))
        ip = request.remote_addr or "?"
        if limiter.count(f"setup:{ip}", 900) >= 10:
            return render_template("setup.html", needs_code=needs_code,
                                   error="Muitas tentativas. Aguarde alguns minutos."), 429
        limiter.add(f"setup:{ip}")
        email = clean(request.form.get("email")).lower()[:254]
        password, confirm = request.form.get("password", "")[:512], request.form.get("confirm", "")[:512]
        code = request.form.get("code", "")[:256]
        errors = {}
        if not EMAIL_RE.match(email):
            errors["email"] = "Informe um e-mail válido."
        err = validate_new_password(password, confirm)
        if err:
            errors["confirm" if "confirmação" in err else "password"] = err
        if needs_code and not hmac.compare_digest(code.encode(), current_app.config["SETUP_CODE"].encode()):
            errors["code"] = "Código de configuração incorreto."
        if errors:
            return render_template("setup.html", needs_code=needs_code, errors=errors, email=email), 422
        with transaction(db):                          # a trava global impede dois cadastros simultâneos
            created = not has_admin(db)
            if created:
                db.execute("INSERT INTO users(email, password_hash, created_at) VALUES(?,?,?)",
                           (email, generate_password_hash(password), iso_now()))
                audit(db, "criar", "sistema", "Administrador criado pela configuração inicial", email=email)
        if created:
            flash("Administrador criado! Entre com seu e-mail e senha.", "success")
        return redirect(url_for("login"))

    @app.post("/sair")
    def logout():
        db = get_db()
        with transaction(db):
            audit(db, "logout", "sistema", "Saída do sistema")
        session.clear()
        flash("Você saiu com segurança.", "info")
        return redirect(url_for("login"))

    @app.get("/recuperar-senha")
    def forgot():
        return render_template("forgot.html")

    @app.post("/recuperar-senha")
    def forgot_post():
        db = get_db()
        email = clean(request.form.get("email")).lower()[:254]
        ip = request.remote_addr or "?"
        if limiter.count(f"forgot:{ip}", 3600) >= 5:
            return render_template("forgot.html", error="Muitos pedidos. Tente novamente mais tarde."), 429
        limiter.add(f"forgot:{ip}")
        user = db.execute("SELECT id, email FROM users WHERE email = ?", (email,)).fetchone()
        if user:
            token = secrets.token_urlsafe(32)
            expires = (now_local().replace(tzinfo=None) + timedelta(minutes=30)).strftime("%Y-%m-%d %H:%M:%S")
            with transaction(db):
                db.execute("UPDATE password_resets SET used_at=? WHERE user_id=? AND used_at IS NULL",
                           (iso_now(), user["id"]))
                db.execute("INSERT INTO password_resets(user_id, token_hash, expires_at, created_at) VALUES(?,?,?,?)",
                           (user["id"], hashlib.sha256(token.encode()).hexdigest(), expires, iso_now()))
                audit(db, "recuperacao", "sistema", "Recuperação de senha solicitada", email=user["email"])
            base = (current_app.config.get("BASE_URL") or request.host_url).rstrip("/")
            deliver_reset_link(user["email"], f"{base}{url_for('reset', token=token)}")
        # resposta idêntica exista o e-mail ou não (evita enumeração de contas)
        return render_template("forgot.html", sent=True)

    def find_reset(token):
        row = get_db().execute(
            "SELECT * FROM password_resets WHERE token_hash=? AND used_at IS NULL",
            (hashlib.sha256(token.encode()).hexdigest(),)).fetchone()
        if not row:
            return None
        if datetime.strptime(row["expires_at"], "%Y-%m-%d %H:%M:%S") < now_local().replace(tzinfo=None):
            return None
        return row

    @app.get("/redefinir-senha/<token>")
    def reset(token):
        if not find_reset(token):
            return render_template("reset.html", invalid=True), 400
        return render_template("reset.html", token=token)

    @app.post("/redefinir-senha/<token>")
    def reset_post(token):
        row = find_reset(token)
        if not row:
            return render_template("reset.html", invalid=True), 400
        pw, confirm = request.form.get("password", ""), request.form.get("confirm", "")
        err = validate_new_password(pw, confirm)
        if err:
            return render_template("reset.html", token=token, error=err), 422
        db = get_db()
        with transaction(db):
            db.execute("UPDATE users SET password_hash=?, failed_attempts=0, locked_until=NULL WHERE id=?",
                       (generate_password_hash(pw), row["user_id"]))
            db.execute("UPDATE password_resets SET used_at=? WHERE user_id=? AND used_at IS NULL",
                       (iso_now(), row["user_id"]))
            email = db.execute("SELECT email FROM users WHERE id=?", (row["user_id"],)).fetchone()["email"]
            audit(db, "senha", "sistema", "Senha redefinida por link de recuperação", email=email)
        flash("Senha redefinida com sucesso. Entre com a nova senha.", "success")
        return redirect(url_for("login"))

    # ======================================================================
    # Painel
    # ======================================================================
    @app.get("/painel")
    def dashboard():
        db = get_db()
        t = today()
        debtors = all_debtors(db)
        stats = summarize(debtors)
        first = date(t.year - 1 if t.month < 12 else t.year, (t.month % 12) + 1, 1)
        monthly = monthly_series(db, first, t)
        recent = db.execute("""
            SELECT 'pagamento' AS kind, p.id AS id, p.paid_date AS dt, p.amount_cents AS cents, d.name AS name,
                   d.id AS debtor_id, p.method AS method, p.created_at AS created_at
              FROM payments p JOIN debtors d ON d.id = p.debtor_id
            UNION ALL
            SELECT 'divida', d.id, d.created_date, d.total_cents, d.name, d.id, NULL, d.created_at FROM debtors d
            ORDER BY dt DESC, created_at DESC LIMIT 8""").fetchall()
        upcoming = sorted((d for d in debtors if d["remaining_cents"] > 0),
                          key=lambda d: (d["due_date"], -d["remaining_cents"]))[:5]
        donut = {"paid": stats["paid"], "late": stats["overdue_cents"],
                 "pending": stats["pending"] - stats["overdue_cents"]}
        cur_m = monthly[-1]["cents"] if monthly else 0
        prev_m = monthly[-2]["cents"] if len(monthly) > 1 else 0
        delta = None if not prev_m else round((cur_m - prev_m) * 100 / prev_m)
        best = max(monthly, key=lambda m: m["cents"]) if monthly else None
        top = sorted((d for d in debtors if d["remaining_cents"] > 0),
                     key=lambda d: -d["remaining_cents"])[:5]
        late = sorted((d for d in debtors if d["overdue"]), key=lambda d: -d["remaining_cents"])[:3]
        month = {"cur": cur_m, "prev": prev_m, "delta": delta, "label": monthly[-1]["full"] if monthly else "",
                 "best": best if best and best["cents"] > 0 else None,
                 "avg": int(sum(m["cents"] for m in monthly) / len(monthly)) if monthly else 0}
        return render_template("dashboard.html", stats=stats, monthly=monthly, recent=recent,
                               top=top, late=late, month=month,
                               upcoming=upcoming, donut=donut, greeting=greeting(),
                               month_total=sum(m["cents"] for m in monthly),
                               prev_login=session.get("prev_login"))

    # ======================================================================
    # Devedores
    # ======================================================================
    @app.get("/devedores")
    def debtors():
        db = get_db()
        q = clean(request.args.get("q"))[:80]
        status = request.args.get("status", "todos")
        sort = request.args.get("sort", "nome")
        direction = "desc" if request.args.get("dir") == "desc" else "asc"
        rows = all_debtors(db)
        counts = {
            "todos": len(rows),
            "aberto": sum(1 for d in rows if d["status"] == "aberto"),
            "parcial": sum(1 for d in rows if d["status"] == "parcial"),
            "quitado": sum(1 for d in rows if d["status"] == "quitado"),
            "atrasado": sum(1 for d in rows if d["overdue"]),
        }
        if status == "atrasado":
            rows = [d for d in rows if d["overdue"]]
        elif status in ("aberto", "parcial", "quitado"):
            rows = [d for d in rows if d["status"] == status]
        else:
            status = "todos"
        if q:
            nq = normalize(q)
            rows = [d for d in rows if nq in normalize(d["name"]) or nq in normalize(d["contact"] or "")]
        keys = {"nome": lambda d: normalize(d["name"]), "valor": lambda d: d["total_cents"],
                "recebido": lambda d: d["paid_cents"], "saldo": lambda d: d["remaining_cents"],
                "vencimento": lambda d: d["due_date"]}
        if sort not in keys:
            sort = "nome"
        rows.sort(key=keys[sort], reverse=(direction == "desc"))
        return render_template("debtors.html", rows=rows, q=q, status=status, counts=counts,
                               sort=sort, direction=direction, stats=summarize(rows))

    @app.post("/devedores/novo")
    def debtor_create():
        data, errors = validate_debtor_form(request.form)
        if errors:
            return respond(False, "Verifique os campos destacados.", errors)
        db = get_db()
        ts = iso_now()
        with transaction(db):
            cur = db.execute(
                "INSERT INTO debtors(name,contact,total_cents,created_date,due_date,description,notes,created_at,updated_at)"
                " VALUES(?,?,?,?,?,?,?,?,?)",
                (data["name"], data["contact"], data["total_cents"], data["created_date"], data["due_date"],
                 data["description"], data["notes"], ts, ts))
            did = cur.lastrowid
            audit(db, "criar", "devedor", f"Devedor cadastrado: {data['name']} ({brl(data['total_cents'])})",
                  entity_id=did, after=data, debtor_id=did, debtor_name=data["name"])
        return respond(True, f"{data['name']} foi cadastrado(a) com sucesso.", redirect_to=url_for("debtor_detail", did=did))

    @app.get("/devedores/<int:did>")
    def debtor_detail(did):
        db = get_db()
        d = get_debtor(db, did)
        if not d:
            abort(404)
        pays, _n, _s = query_payments(db, debtor_id=did)
        log = decorate_audit(db.execute(
            "SELECT * FROM audit_log WHERE debtor_id=? ORDER BY id DESC LIMIT 15", (did,)).fetchall())
        paid_on = d["last_payment_date"] if d["status"] == "quitado" else None
        return render_template("debtor_detail.html", d=d, pays=pays, log=log, paid_on=paid_on)

    @app.post("/devedores/<int:did>/editar")
    def debtor_edit(did):
        data, errors = validate_debtor_form(request.form)
        db = get_db()
        try:
            with transaction(db):
                d = get_debtor(db, did)
                if not d:
                    abort(404)
                if not errors.get("total") and data["total_cents"] is not None and data["total_cents"] < d["paid_cents"]:
                    errors["total"] = (f"O valor não pode ser menor que o já recebido ({brl(d['paid_cents'])}). "
                                       "Ajuste ou exclua pagamentos antes.")
                if errors:
                    raise ValidationError(errors)
                fields = ("name", "contact", "total_cents", "created_date", "due_date", "description", "notes")
                before = {k: d[k] for k in fields}
                db.execute("UPDATE debtors SET name=?,contact=?,total_cents=?,created_date=?,due_date=?,"
                           "description=?,notes=?,updated_at=? WHERE id=?",
                           (data["name"], data["contact"], data["total_cents"], data["created_date"],
                            data["due_date"], data["description"], data["notes"], iso_now(), did))
                audit(db, "editar", "devedor", f"Cadastro de {data['name']} atualizado", entity_id=did,
                      before=before, after=data, debtor_id=did, debtor_name=data["name"])
        except ValidationError as e:
            return respond(False, "Verifique os campos destacados.", e.errors)
        return respond(True, "Cadastro atualizado.", redirect_to=url_for("debtor_detail", did=did))

    @app.post("/devedores/<int:did>/excluir")
    def debtor_delete(did):
        db = get_db()
        if not get_debtor(db, did):
            abort(404)
        if not using_pg():
            make_backup("antes-excluir")        # rede de segurança antes de apagar (SQLite)
        with transaction(db):
            d = get_debtor(db, did)
            pays = [dict(p) for p in db.execute("SELECT * FROM payments WHERE debtor_id=? ORDER BY paid_date, id", (did,))]
            snapshot = {k: d[k] for k in ("name", "contact", "total_cents", "created_date", "due_date",
                                           "description", "notes")}
            snapshot["payments"] = pays
            db.execute("DELETE FROM debtors WHERE id=?", (did,))
            audit(db, "excluir", "devedor",
                  f"Devedor excluído: {d['name']} (dívida {brl(d['total_cents'])}, {len(pays)} pagamento(s))",
                  entity_id=did, before=snapshot, debtor_id=did, debtor_name=d["name"])
        note = "Os dados ficaram guardados no registro de alterações." if using_pg() \
            else "Um backup foi salvo antes da exclusão."
        return respond(True, f"{d['name']} foi excluído(a). {note}", redirect_to=url_for("debtors"))

    # ======================================================================
    # Pagamentos
    # ======================================================================
    @app.post("/devedores/<int:did>/pagamentos")
    def payment_create(did):
        data, errors = validate_payment_form(request.form)
        db = get_db()
        try:
            with transaction(db):
                d = get_debtor(db, did)
                if not d:
                    abort(404)
                if d["remaining_cents"] <= 0:
                    errors["_form"] = "Esta dívida já está quitada."
                elif not errors.get("amount") and data["amount_cents"] > d["remaining_cents"]:
                    errors["amount"] = f"O valor excede o saldo restante de {brl(d['remaining_cents'])}."
                if errors:
                    raise ValidationError(errors)
                ts = iso_now()
                cur = db.execute(
                    "INSERT INTO payments(debtor_id,amount_cents,paid_date,method,notes,created_at,updated_at)"
                    " VALUES(?,?,?,?,?,?,?)",
                    (did, data["amount_cents"], data["paid_date"], data["method"], data["notes"], ts, ts))
                new_rem = d["remaining_cents"] - data["amount_cents"]
                audit(db, "criar", "pagamento",
                      f"Pagamento de {brl(data['amount_cents'])} de {d['name']} via {data['method']}"
                      f" (saldo restante {brl(new_rem)})",
                      entity_id=cur.lastrowid, after=dict(data, debtor_id=did), debtor_id=did, debtor_name=d["name"])
        except ValidationError as e:
            return respond(False, e.errors.get("_form") or "Verifique os campos destacados.", e.errors)
        if new_rem == 0:
            msg = f"Dívida de {d['name']} quitada! Pagamento de {brl(data['amount_cents'])} registrado."
        else:
            msg = f"Pagamento de {brl(data['amount_cents'])} registrado. Saldo restante: {brl(new_rem)}."
        return respond(True, msg, redirect_to=request.form.get("return_to") if safe_next(request.form.get("return_to"))
                       else url_for("debtor_detail", did=did))

    @app.post("/pagamentos/<int:pid>/editar")
    def payment_edit(pid):
        data, errors = validate_payment_form(request.form)
        db = get_db()
        try:
            with transaction(db):
                row = db.execute("SELECT * FROM payments WHERE id=?", (pid,)).fetchone()
                if not row:
                    abort(404)
                d = get_debtor(db, row["debtor_id"])
                allowed = d["remaining_cents"] + row["amount_cents"]
                if not errors.get("amount") and data["amount_cents"] > allowed:
                    errors["amount"] = f"O valor máximo permitido para este pagamento é {brl(allowed)}."
                if errors:
                    raise ValidationError(errors)
                before = {k: row[k] for k in ("amount_cents", "paid_date", "method", "notes")}
                db.execute("UPDATE payments SET amount_cents=?,paid_date=?,method=?,notes=?,updated_at=? WHERE id=?",
                           (data["amount_cents"], data["paid_date"], data["method"], data["notes"], iso_now(), pid))
                audit(db, "editar", "pagamento",
                      f"Pagamento de {d['name']} alterado de {brl(before['amount_cents'])} para {brl(data['amount_cents'])}",
                      entity_id=pid, before=before, after=data, debtor_id=d["id"], debtor_name=d["name"])
        except ValidationError as e:
            return respond(False, "Verifique os campos destacados.", e.errors)
        return respond(True, "Pagamento atualizado. Os saldos foram recalculados.",
                       redirect_to=request.form.get("return_to") if safe_next(request.form.get("return_to"))
                       else url_for("debtor_detail", did=d["id"]))

    @app.post("/pagamentos/<int:pid>/excluir")
    def payment_delete(pid):
        db = get_db()
        with transaction(db):
            row = db.execute("SELECT * FROM payments WHERE id=?", (pid,)).fetchone()
            if not row:
                abort(404)
            d = get_debtor(db, row["debtor_id"])
            before = {k: row[k] for k in ("debtor_id", "amount_cents", "paid_date", "method", "notes")}
            db.execute("DELETE FROM payments WHERE id=?", (pid,))
            audit(db, "excluir", "pagamento",
                  f"Pagamento de {brl(row['amount_cents'])} de {d['name']} excluído "
                  f"(saldo volta a {brl(d['remaining_cents'] + row['amount_cents'])})",
                  entity_id=pid, before=before, debtor_id=d["id"], debtor_name=d["name"])
        return respond(True, "Pagamento excluído. O saldo devedor foi atualizado.",
                       redirect_to=request.form.get("return_to") if safe_next(request.form.get("return_to"))
                       else url_for("debtor_detail", did=d["id"]))

    # ======================================================================
    # Gastos pessoais (cartão de crédito, débito, PIX, dinheiro...)
    # ======================================================================
    @app.get("/gastos")
    def expenses():
        db = get_db()
        first, nxt, prev = month_bounds(request.args.get("mes", ""))
        cat = request.args.get("categoria", "")
        meth = request.args.get("forma", "")
        q = clean(request.args.get("q"))[:80]
        where, params = ["spent_date >= ?", "spent_date < ?"], [first.isoformat(), nxt.isoformat()]
        if cat in EXPENSE_CATEGORIES:
            where.append("category = ?")
            params.append(cat)
        else:
            cat = ""
        if meth in EXPENSE_METHODS:
            where.append("method = ?")
            params.append(meth)
        else:
            meth = ""
        if q:
            where.append("(" + norm_expr(db, "description") + " LIKE ? ESCAPE '\\' OR "
                         + norm_expr(db, "COALESCE(card,'')") + " LIKE ? ESCAPE '\\')")
            like = f"%{like_escape(normalize(q))}%"
            params += [like, like]
        rows = [dict(r) for r in db.execute(
            "SELECT * FROM expenses WHERE " + " AND ".join(where) +
            " ORDER BY spent_date DESC, id DESC LIMIT 500", params).fetchall()]
        month = expense_summary(db, first, nxt)
        before = expense_summary(db, prev, first)
        delta = None if not before["total"] else round((month["total"] - before["total"]) * 100 / before["total"])
        credit = next((m["cents"] for m in month["methods"] if m["k"] == "Cartão de crédito"), 0)
        days = (min(today(), nxt - timedelta(days=1)) - first).days + 1 if first <= today() else 0
        avg_day = int(month["total"] / days) if days > 0 else 0
        filtered_total = sum(r["amount_cents"] for r in rows)
        ym = f"{first.year}-{first.month:02d}"
        cur_ym = f"{today().year}-{today().month:02d}"
        return render_template(
            "expenses.html", rows=rows, month=month, delta=delta, credit=credit, avg_day=avg_day,
            ym=ym, cur_ym=cur_ym, label=month_label(ym, full=True, with_year=True),
            prev_ym=f"{prev.year}-{prev.month:02d}", next_ym=f"{nxt.year}-{nxt.month:02d}",
            is_current=ym == cur_ym, cat=cat, meth=meth, q=q, filtered_total=filtered_total,
            filtered=bool(cat or meth or q), categories=EXPENSE_CATEGORIES, methods=EXPENSE_METHODS,
            top_cat_cents=month["cats"][0]["cents"] if month["cats"] else 0)

    @app.post("/gastos/novo")
    def expense_create():
        data, errors = validate_expense_form(request.form)
        if errors:
            return respond(False, "Verifique os campos destacados.", errors)
        db = get_db()
        ts = iso_now()
        with transaction(db):
            cur = db.execute(
                "INSERT INTO expenses(description,amount_cents,spent_date,category,method,card,notes,created_at,updated_at)"
                " VALUES(?,?,?,?,?,?,?,?,?)",
                (data["description"], data["amount_cents"], data["spent_date"], data["category"], data["method"],
                 data["card"], data["notes"], ts, ts))
            audit(db, "criar", "gasto", f"Gasto de {brl(data['amount_cents'])} em {data['description']} ({data['method']})",
                  entity_id=cur.lastrowid, after=data)
        return respond(True, f"Gasto de {brl(data['amount_cents'])} registrado.",
                       redirect_to=expense_return(data["spent_date"]))

    @app.post("/gastos/<int:eid>/editar")
    def expense_edit(eid):
        data, errors = validate_expense_form(request.form)
        if errors:
            return respond(False, "Verifique os campos destacados.", errors)
        db = get_db()
        with transaction(db):
            row = db.execute("SELECT * FROM expenses WHERE id=?", (eid,)).fetchone()
            if not row:
                abort(404)
            keys = ("description", "amount_cents", "spent_date", "category", "method", "card", "notes")
            before = {k: row[k] for k in keys}
            db.execute("UPDATE expenses SET description=?,amount_cents=?,spent_date=?,category=?,method=?,card=?,"
                       "notes=?,updated_at=? WHERE id=?",
                       (data["description"], data["amount_cents"], data["spent_date"], data["category"],
                        data["method"], data["card"], data["notes"], iso_now(), eid))
            audit(db, "editar", "gasto", f"Gasto «{data['description']}» alterado de {brl(before['amount_cents'])} "
                  f"para {brl(data['amount_cents'])}", entity_id=eid, before=before, after=data)
        return respond(True, "Gasto atualizado.", redirect_to=expense_return(data["spent_date"]))

    @app.post("/gastos/<int:eid>/excluir")
    def expense_delete(eid):
        db = get_db()
        with transaction(db):
            row = db.execute("SELECT * FROM expenses WHERE id=?", (eid,)).fetchone()
            if not row:
                abort(404)
            before = {k: row[k] for k in ("description", "amount_cents", "spent_date", "category", "method", "card", "notes")}
            db.execute("DELETE FROM expenses WHERE id=?", (eid,))
            audit(db, "excluir", "gasto", f"Gasto de {brl(row['amount_cents'])} em {row['description']} excluído",
                  entity_id=eid, before=before)
        return respond(True, "Gasto excluído.", redirect_to=expense_return(row["spent_date"], keep=True))

    def expense_return(spent_iso, keep=False):
        """Volta para a lista do mês do gasto; na exclusão, mantém mês e filtros de onde a pessoa estava."""
        back = request.form.get("return_to") if keep else None
        if back and safe_next(back) and back.startswith("/gastos"):
            return back
        return url_for("expenses", mes=spent_iso[:7])

    # ======================================================================
    # Histórico financeiro
    # ======================================================================
    @app.get("/historico")
    def history():
        db = get_db()
        tab = "alteracoes" if request.args.get("aba") == "alteracoes" else "pagamentos"
        try:
            page = int(request.args.get("p", "1"))
        except ValueError:
            page = 1
        if tab == "pagamentos":
            q = clean(request.args.get("q"))[:80]
            method = request.args.get("forma", "")
            d_from, d_to = optional_date(request.args.get("de")), optional_date(request.args.get("ate"))
            _r, n, s = query_payments(db, q, method, d_from, d_to)
            pg = paginate(n, page, 25)
            rows, _n, _s = query_payments(db, q, method, d_from, d_to, limit=pg["per"], offset=pg["offset"])
            return render_template("history.html", tab=tab, rows=rows, pg=pg, sum_cents=s, q=q, method=method,
                                   d_from=d_from, d_to=d_to)
        entity = request.args.get("tipo", "")
        where, params = "", []
        if entity in ("devedor", "pagamento", "gasto", "sistema"):
            where, params = " WHERE entity = ?", [entity]
        total = db.execute(f"SELECT COUNT(*) AS n FROM audit_log{where}", params).fetchone()["n"]
        pg = paginate(total, page, 30)
        logs = decorate_audit(db.execute(
            f"SELECT * FROM audit_log{where} ORDER BY id DESC LIMIT ? OFFSET ?",
            params + [pg["per"], pg["offset"]]).fetchall())
        return render_template("history.html", tab=tab, logs=logs, pg=pg, entity=entity)

    # ======================================================================
    # Relatórios
    # ======================================================================
    @app.get("/relatorios")
    def reports():
        d_from, d_to = report_range()
        rep = build_report(get_db(), d_from, d_to)
        return render_template("reports.html", rep=rep, d_from=d_from.isoformat(), d_to=d_to.isoformat(),
                               receipts=rep["receipts"][:100])

    @app.get("/relatorios/exportar/<fmt>")
    def report_export(fmt):
        if fmt not in ("pdf", "xlsx"):
            abort(404)
        d_from, d_to = report_range()
        rep = build_report(get_db(), d_from, d_to)
        db = get_db()
        with transaction(db):
            audit(db, "exportar", "sistema", f"Relatório exportado em {fmt.upper()} ({date_br(d_from)} a {date_br(d_to)})")
        name = f"gm-financas-relatorio-{d_from.isoformat()}-a-{d_to.isoformat()}.{fmt}"
        if fmt == "pdf":
            return send_file(io.BytesIO(build_pdf(rep)), mimetype="application/pdf", as_attachment=True, download_name=name)
        return send_file(io.BytesIO(build_xlsx(rep)), as_attachment=True, download_name=name,
                         mimetype="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")

    # ======================================================================
    # Segurança
    # ======================================================================
    @app.get("/seguranca")
    def security():
        db = get_db()
        counts = {
            "debtors": db.execute("SELECT COUNT(*) AS n FROM debtors").fetchone()["n"],
            "payments": db.execute("SELECT COUNT(*) AS n FROM payments").fetchone()["n"],
            "audit": db.execute("SELECT COUNT(*) AS n FROM audit_log").fetchone()["n"],
        }
        logins = db.execute("SELECT * FROM audit_log WHERE entity='sistema' AND action IN "
                            "('login','login_falha') ORDER BY id DESC LIMIT 8").fetchall()
        return render_template("security.html", backups=list_backups(), counts=counts,
                               min_password=MIN_PASSWORD, logins=logins, prev_login=session.get("prev_login"))

    @app.post("/seguranca/senha")
    def password_change():
        db = get_db()
        current_pw = request.form.get("current", "")
        new_pw, confirm = request.form.get("password", ""), request.form.get("confirm", "")
        errors = {}
        user = db.execute("SELECT * FROM users WHERE id=?", (g.user["id"],)).fetchone()
        if limiter.count(f"pw:{g.user['id']}", 900) >= 8:
            return respond(False, "Muitas tentativas. Aguarde alguns minutos.", {"current": "Aguarde alguns minutos."}, status=429)
        if not check_password_hash(user["password_hash"], current_pw):
            limiter.add(f"pw:{g.user['id']}")
            errors["current"] = "Senha atual incorreta."
        err = validate_new_password(new_pw, confirm)
        if err:
            errors["confirm" if "confirmação" in err else "password"] = err
        elif check_password_hash(user["password_hash"], new_pw):
            errors["password"] = "A nova senha deve ser diferente da atual."
        if errors:
            return respond(False, "Não foi possível alterar a senha.", errors)
        with transaction(db):
            db.execute("UPDATE users SET password_hash=? WHERE id=?", (generate_password_hash(new_pw), user["id"]))
            audit(db, "senha", "sistema", "Senha alterada pelo administrador")
        return respond(True, "Senha alterada com sucesso.", redirect_to=url_for("security"))

    @app.get("/seguranca/exportar")
    def export_json():
        db = get_db()
        data = {"sistema": "GM Finanças", "formato": 1, "exportado_em": iso_now()}
        for table in ("debtors", "payments", "expenses", "audit_log"):      # nomes fixos (nunca vêm do usuário)
            data[table] = [dict(r) for r in db.execute(f"SELECT * FROM {table} ORDER BY id").fetchall()]
        with transaction(db):
            audit(db, "exportar", "sistema", "Backup completo exportado em JSON")
        buf = io.BytesIO(json.dumps(data, ensure_ascii=False, indent=1, default=str).encode("utf-8"))
        return send_file(buf, mimetype="application/json", as_attachment=True,
                         download_name=f"gm-financas-backup-{now_local():%Y%m%d-%H%M}.json")

    @app.post("/seguranca/backup")
    def backup_create():
        if using_pg():
            flash("Com o banco PostgreSQL use a exportação completa (JSON).", "info")
            return redirect(url_for("security"))
        path = make_backup("manual")
        db = get_db()
        with transaction(db):
            audit(db, "backup", "sistema", f"Backup manual criado ({path.name})")
        flash("Backup criado com sucesso.", "success")
        return redirect(url_for("security"))

    @app.get("/seguranca/backup/<name>")
    def backup_download(name):
        if not BACKUP_RE.match(name):
            abort(404)
        path = Path(current_app.config["BACKUP_DIR"]) / name
        if not path.is_file():
            abort(404)
        return send_file(path, as_attachment=True, download_name=name, mimetype="application/octet-stream")

    # ======================================================================
    # Erros
    # ======================================================================
    @app.errorhandler(404)
    def not_found(_e):
        if wants_json():
            return jsonify(ok=False, message="Registro não encontrado."), 404
        return render_template("error.html", code=404, title="Página não encontrada",
                               text="O endereço acessado não existe ou o registro foi removido."), 404

    @app.errorhandler(DatabaseUnavailable)
    def db_unavailable(exc):
        current_app.logger.error("Banco de dados indisponível: %s", exc)
        if wants_json():
            return jsonify(ok=False, message="Banco de dados indisponível no momento. Tente novamente."), 503
        return render_template("error.html", code=503, title="Banco de dados indisponível",
                               text="Não foi possível conectar ao banco de dados. Aguarde um instante e atualize a página."), 503

    @app.errorhandler(413)
    def too_large(_e):
        return render_template("error.html", code=413, title="Envio muito grande", text="Reduza o tamanho dos dados."), 413

    @app.errorhandler(500)
    def server_error(_e):
        if wants_json():
            return jsonify(ok=False, message="Erro interno. Nada foi salvo; tente novamente."), 500
        return render_template("error.html", code=500, title="Algo deu errado",
                               text="Ocorreu um erro inesperado. Seus dados anteriores continuam seguros."), 500

    return app


if __name__ == "__main__":
    application = create_app()
    application.run(host=os.environ.get("GM_HOST", "127.0.0.1"),
                    port=int(os.environ.get("GM_PORT", "5000")), debug=False)
