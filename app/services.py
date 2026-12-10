"""Consultas e cálculos financeiros. Tudo SEMPRE filtrado pelo usuário dono."""
from collections import OrderedDict
from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from math import ceil

from sqlalchemy import and_, case, func

from .extensions import db
from .models import ZERO, Debt, Debtor, Payment, debt_paid_subquery

MONTHS_PT = ["jan", "fev", "mar", "abr", "mai", "jun", "jul", "ago", "set", "out", "nov", "dez"]

SORT_OPTIONS = OrderedDict([
    ("maior", "Maior dívida"),
    ("nome", "Nome (A–Z)"),
    ("emprestado", "Maior valor emprestado"),
    ("recentes", "Cadastro mais recente"),
    ("vencimento", "Vencimento mais próximo"),
])
STATUS_OPTIONS = OrderedDict([("todas", "Todas"), ("abertas", "Em aberto"), ("quitadas", "Quitadas")])


def _dec(value):
    return Decimal(value or 0).quantize(Decimal("0.01"))


@dataclass
class DebtorRow:
    debtor: Debtor
    lent: Decimal
    received: Decimal
    pending: Decimal
    open_count: int
    debt_count: int
    next_due: date | None

    @property
    def status(self):
        if not self.debt_count:
            return "sem_dividas"
        return "aberta" if self.open_count else "quitada"


class Page:
    def __init__(self, items, page, per_page, total):
        self.items, self.page, self.per_page, self.total = items, page, per_page, total
        self.pages = max(1, ceil(total / per_page)) if per_page else 1
        self.has_prev = page > 1
        self.has_next = page < self.pages
        self.prev_num = page - 1
        self.next_num = page + 1


def debtors_query(user_id, search=None, status="todas", sort="maior"):
    paid = debt_paid_subquery(user_id)
    paid_amt = func.coalesce(paid.c.paid, 0)
    lent = func.coalesce(func.sum(Debt.amount), 0).label("lent")
    received = func.coalesce(func.sum(paid_amt), 0).label("received")
    pending = func.coalesce(
        func.sum(case((Debt.status == Debt.STATUS_OPEN, Debt.amount - paid_amt), else_=0)), 0
    ).label("pending")
    open_count = func.count(case((Debt.status == Debt.STATUS_OPEN, Debt.id))).label("open_count")
    debt_count = func.count(Debt.id).label("debt_count")
    next_due = func.min(case((Debt.status == Debt.STATUS_OPEN, Debt.due_date))).label("next_due")

    q = (
        db.select(Debtor, lent, received, pending, open_count, debt_count, next_due)
        .outerjoin(Debt, and_(Debt.debtor_id == Debtor.id, Debt.user_id == user_id))
        .outerjoin(paid, paid.c.debt_id == Debt.id)
        .where(Debtor.user_id == user_id)
        .group_by(Debtor.id)
    )
    if search:
        q = q.where(Debtor.full_name.icontains(search.strip(), autoescape=True))
    if status == "abertas":
        q = q.having(open_count > 0)
    elif status == "quitadas":
        q = q.having(and_(debt_count > 0, open_count == 0))

    order = {
        "nome": [func.lower(Debtor.full_name).asc()],
        "emprestado": [lent.desc(), Debtor.full_name.asc()],
        "recentes": [Debtor.created_at.desc(), Debtor.id.desc()],
        "vencimento": [case((next_due.is_(None), 1), else_=0), next_due.asc(), Debtor.full_name.asc()],
    }.get(sort, [pending.desc(), Debtor.full_name.asc()])
    return q.order_by(*order)


def _rows(result):
    return [
        DebtorRow(r[0], _dec(r.lent), _dec(r.received), _dec(r.pending), r.open_count, r.debt_count, r.next_due)
        for r in result
    ]


def list_debtors(user_id, search=None, status="todas", sort="maior", page=1, per_page=15):
    q = debtors_query(user_id, search, status, sort)
    total = db.session.scalar(db.select(func.count()).select_from(q.order_by(None).subquery()))
    page = max(1, page)
    result = db.session.execute(q.limit(per_page).offset((page - 1) * per_page))
    return Page(_rows(result), page, per_page, total)


def all_debtors(user_id, search=None, status="todas", sort="maior"):
    return _rows(db.session.execute(debtors_query(user_id, search, status, sort)))


def dashboard_stats(user_id, today):
    paid = debt_paid_subquery(user_id)
    paid_amt = func.coalesce(paid.c.paid, 0)
    row = db.session.execute(
        db.select(
            func.coalesce(func.sum(Debt.amount), 0).label("lent"),
            func.coalesce(func.sum(case((Debt.status == Debt.STATUS_OPEN, Debt.amount - paid_amt), else_=0)), 0)
            .label("pending"),
            func.count(case((Debt.status == Debt.STATUS_OPEN, Debt.id))).label("open"),
            func.count(case((Debt.status == Debt.STATUS_PAID, Debt.id))).label("paid"),
            func.count(case((and_(Debt.status == Debt.STATUS_OPEN, Debt.due_date < today), Debt.id)))
            .label("overdue"),
        )
        .select_from(Debt)
        .outerjoin(paid, paid.c.debt_id == Debt.id)
        .where(Debt.user_id == user_id)
    ).one()
    received = db.session.scalar(
        db.select(func.coalesce(func.sum(Payment.amount), 0)).where(Payment.user_id == user_id)
    )
    people = db.session.scalar(db.select(func.count(Debtor.id)).where(Debtor.user_id == user_id))
    month_start = today.replace(day=1)
    received_month = db.session.scalar(
        db.select(func.coalesce(func.sum(Payment.amount), 0))
        .where(Payment.user_id == user_id, Payment.paid_on >= month_start, Payment.paid_on <= today)
    )
    lent, pending, received = _dec(row.lent), _dec(row.pending), _dec(received)
    return {
        "total_lent": lent,
        "total_pending": pending,
        "total_received": received,
        "received_month": _dec(received_month),
        "people": people,
        "open_debts": row.open,
        "paid_debts": row.paid,
        "overdue_debts": row.overdue,
        "recovery_rate": int((received / lent) * 100) if lent > 0 else 0,
    }


def recent_payments(user_id, limit=8):
    return db.session.execute(
        db.select(Payment, Debtor)
        .join(Debt, Debt.id == Payment.debt_id)
        .join(Debtor, Debtor.id == Debt.debtor_id)
        .where(Payment.user_id == user_id)
        .order_by(Payment.paid_on.desc(), Payment.id.desc())
        .limit(limit)
    ).all()


def upcoming_due(user_id, limit=5):
    return db.session.scalars(
        db.select(Debt)
        .where(Debt.user_id == user_id, Debt.status == Debt.STATUS_OPEN, Debt.due_date.is_not(None))
        .order_by(Debt.due_date.asc())
        .limit(limit)
    ).all()


def _shift_month(d, delta):
    month = d.month - 1 + delta
    return date(d.year + month // 12, month % 12 + 1, 1)


def monthly_series(user_id, today, months=12):
    """Recebimentos e empréstimos por mês (últimos N meses)."""
    start = _shift_month(today.replace(day=1), -(months - 1))
    keys = [_shift_month(start, i) for i in range(months)]
    received = {k: ZERO for k in keys}
    lent = {k: ZERO for k in keys}
    for paid_on, amount in db.session.execute(
        db.select(Payment.paid_on, Payment.amount).where(Payment.user_id == user_id, Payment.paid_on >= start)
    ):
        k = paid_on.replace(day=1)
        if k in received:
            received[k] += amount
    for loan_date, amount in db.session.execute(
        db.select(Debt.loan_date, Debt.amount).where(Debt.user_id == user_id, Debt.loan_date >= start)
    ):
        k = loan_date.replace(day=1)
        if k in lent:
            lent[k] += amount
    return {
        "labels": [f"{MONTHS_PT[k.month - 1]}/{str(k.year)[2:]}" for k in keys],
        "received": [float(received[k]) for k in keys],
        "lent": [float(lent[k]) for k in keys],
    }


def payments_in_period(user_id, start=None, end=None, search=None):
    q = (
        db.select(Payment, Debt, Debtor)
        .join(Debt, Debt.id == Payment.debt_id)
        .join(Debtor, Debtor.id == Debt.debtor_id)
        .where(Payment.user_id == user_id)
    )
    if start:
        q = q.where(Payment.paid_on >= start)
    if end:
        q = q.where(Payment.paid_on <= end)
    if search:
        q = q.where(Debtor.full_name.icontains(search.strip(), autoescape=True))
    rows = db.session.execute(q.order_by(Payment.paid_on.desc(), Payment.id.desc())).all()
    total = sum((p.amount for p, _, _ in rows), ZERO)
    return rows, total
