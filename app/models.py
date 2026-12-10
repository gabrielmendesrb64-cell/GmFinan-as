"""
Modelos (tabelas) do banco de dados.

Regra de ouro da segurança: TODA tabela financeira tem a coluna user_id e
TODA consulta filtra por ela. Assim um usuário nunca enxerga dados de outro.
"""
import secrets
from datetime import datetime, timezone
from decimal import Decimal

from flask_login import UserMixin
from sqlalchemy import CheckConstraint, Index, func
from werkzeug.security import check_password_hash, generate_password_hash

from .extensions import db

ZERO = Decimal("0.00")


def utcnow():
    return datetime.now(timezone.utc)


def new_session_token():
    return secrets.token_urlsafe(32)


class User(UserMixin, db.Model):
    __tablename__ = "users"

    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String(120), nullable=False)
    email = db.Column(db.String(255), nullable=False, unique=True, index=True)
    password_hash = db.Column(db.String(255), nullable=False)
    is_admin = db.Column(db.Boolean, nullable=False, default=False)
    is_active_account = db.Column(db.Boolean, nullable=False, default=True)
    # Token da sessão: trocá-lo desconecta o usuário de todos os aparelhos
    # (usado ao trocar/recuperar a senha).
    session_token = db.Column(db.String(64), nullable=False, unique=True, default=new_session_token)
    created_at = db.Column(db.DateTime(timezone=True), nullable=False, default=utcnow)
    last_login_at = db.Column(db.DateTime(timezone=True))

    debtors = db.relationship("Debtor", back_populates="user", cascade="all, delete-orphan", lazy="dynamic")

    # --- senha ------------------------------------------------------------
    def set_password(self, password):
        # scrypt: algoritmo de hash forte e lento de propósito (contra força bruta)
        self.password_hash = generate_password_hash(password, method="scrypt")
        self.session_token = new_session_token()

    def check_password(self, password):
        return check_password_hash(self.password_hash, password)

    # --- Flask-Login ------------------------------------------------------
    def get_id(self):
        return self.session_token

    @property
    def is_active(self):
        return bool(self.is_active_account)

    @property
    def first_name(self):
        return (self.name or "").split(" ")[0]


class Debtor(db.Model):
    """Pessoa que me deve."""

    __tablename__ = "debtors"

    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    full_name = db.Column(db.String(150), nullable=False)
    phone = db.Column(db.String(20), nullable=False)
    cpf = db.Column(db.String(14))
    description = db.Column(db.String(500))
    notes = db.Column(db.Text)
    created_at = db.Column(db.DateTime(timezone=True), nullable=False, default=utcnow)
    updated_at = db.Column(db.DateTime(timezone=True), nullable=False, default=utcnow, onupdate=utcnow)

    user = db.relationship("User", back_populates="debtors")
    debts = db.relationship(
        "Debt", back_populates="debtor", cascade="all, delete-orphan",
        order_by="Debt.loan_date.desc(), Debt.id.desc()",
    )

    __table_args__ = (Index("ix_debtors_user_name", "user_id", "full_name"),)

    # Totais calculados em Python (para a página individual)
    @property
    def total_lent(self):
        return sum((d.amount for d in self.debts), ZERO)

    @property
    def total_paid(self):
        return sum((d.total_paid for d in self.debts), ZERO)

    @property
    def total_pending(self):
        return sum((d.pending for d in self.debts), ZERO)

    @property
    def open_debts_count(self):
        return sum(1 for d in self.debts if d.status == Debt.STATUS_OPEN)

    @property
    def status(self):
        if not self.debts:
            return "sem_dividas"
        return "aberta" if self.open_debts_count else "quitada"


class Debt(db.Model):
    """Um empréstimo feito a uma pessoa. Uma pessoa pode ter vários."""

    __tablename__ = "debts"
    STATUS_OPEN = "aberta"
    STATUS_PAID = "quitada"

    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    debtor_id = db.Column(db.Integer, db.ForeignKey("debtors.id", ondelete="CASCADE"), nullable=False, index=True)
    description = db.Column(db.String(255))
    amount = db.Column(db.Numeric(14, 2), nullable=False)
    loan_date = db.Column(db.Date, nullable=False)
    due_date = db.Column(db.Date)
    notes = db.Column(db.Text)
    status = db.Column(db.String(10), nullable=False, default=STATUS_OPEN, index=True)
    settled_on = db.Column(db.Date)
    created_at = db.Column(db.DateTime(timezone=True), nullable=False, default=utcnow)
    updated_at = db.Column(db.DateTime(timezone=True), nullable=False, default=utcnow, onupdate=utcnow)

    debtor = db.relationship("Debtor", back_populates="debts")
    payments = db.relationship(
        "Payment", back_populates="debt", cascade="all, delete-orphan",
        order_by="Payment.paid_on.desc(), Payment.id.desc()",
    )

    __table_args__ = (
        CheckConstraint("amount > 0", name="amount_positive"),
        CheckConstraint("status IN ('aberta', 'quitada')", name="status_valid"),
    )

    @property
    def total_paid(self):
        return sum((p.amount for p in self.payments), ZERO)

    @property
    def balance(self):
        """Valor original - total de pagamentos (pode ser negativo se pagou a mais)."""
        return Decimal(self.amount) - self.total_paid

    @property
    def pending(self):
        return max(self.balance, ZERO)

    @property
    def overpaid(self):
        return max(-self.balance, ZERO)

    @property
    def progress(self):
        if not self.amount:
            return 0
        pct = int((self.total_paid / Decimal(self.amount)) * 100)
        return max(0, min(pct, 100))

    def recalculate_status(self):
        """Marca como QUITADA automaticamente quando o saldo chega a zero."""
        if self.balance <= ZERO:
            self.status = self.STATUS_PAID
            last = max((p.paid_on for p in self.payments), default=None)
            self.settled_on = last
        else:
            self.status = self.STATUS_OPEN
            self.settled_on = None


class Payment(db.Model):
    __tablename__ = "payments"

    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    debt_id = db.Column(db.Integer, db.ForeignKey("debts.id", ondelete="CASCADE"), nullable=False, index=True)
    amount = db.Column(db.Numeric(14, 2), nullable=False)
    paid_on = db.Column(db.Date, nullable=False, index=True)
    notes = db.Column(db.String(500))
    created_at = db.Column(db.DateTime(timezone=True), nullable=False, default=utcnow)

    debt = db.relationship("Debt", back_populates="payments")

    __table_args__ = (CheckConstraint("amount > 0", name="amount_positive"),)


class LoginAttempt(db.Model):
    """Registro de tentativas de login — usado para bloquear força bruta.

    Fica no banco (e não na memória) para funcionar mesmo com vários
    processos/servidores e sobreviver a reinícios.
    """

    __tablename__ = "login_attempts"

    id = db.Column(db.Integer, primary_key=True)
    email = db.Column(db.String(255), nullable=False, index=True)
    ip_address = db.Column(db.String(64), nullable=False, index=True)
    kind = db.Column(db.String(20), nullable=False, default="login")  # login | reset
    success = db.Column(db.Boolean, nullable=False, default=False)
    created_at = db.Column(db.DateTime(timezone=True), nullable=False, default=utcnow, index=True)


def debt_paid_subquery(user_id):
    """Subconsulta: total pago por dívida (somente do usuário informado)."""
    return (
        db.select(Payment.debt_id.label("debt_id"), func.sum(Payment.amount).label("paid"))
        .where(Payment.user_id == user_id)
        .group_by(Payment.debt_id)
        .subquery()
    )
