"""Formulários com validação no servidor (WTForms) e proteção CSRF automática."""
import re

from flask_wtf import FlaskForm
from wtforms import BooleanField, DateField, EmailField, PasswordField, StringField, TextAreaField
from wtforms.validators import DataRequired, Email, EqualTo, Length, Optional, ValidationError

from .utils import format_cpf, only_digits, parse_money, valid_cpf

REQ = "Campo obrigatório."


def strip_filter(value):
    return value.strip() if isinstance(value, str) else value


def lower_filter(value):
    return value.strip().lower() if isinstance(value, str) else value


def password_strength(form, field):
    pwd = field.data or ""
    if len(pwd) < 8:
        raise ValidationError("A senha deve ter pelo menos 8 caracteres.")
    if not re.search(r"[A-Za-z]", pwd) or not re.search(r"\d", pwd):
        raise ValidationError("A senha deve conter letras e números.")


class MoneyField(StringField):
    """Campo de dinheiro: aceita "5.000,00", "5000,00" ou "5000.00"."""

    decimal = None

    def process_formdata(self, valuelist):
        super().process_formdata(valuelist)
        self.decimal = parse_money(self.data) if self.data else None

    def pre_validate(self, form):
        if self.data and self.decimal is None:
            raise ValidationError("Valor inválido. Use o formato 1.234,56.")
        if self.decimal is not None and self.decimal <= 0:
            raise ValidationError("O valor deve ser maior que zero.")


# ---------------------------------------------------------------- autenticação
class LoginForm(FlaskForm):
    email = EmailField("E-mail", filters=[lower_filter],
                       validators=[DataRequired(REQ), Email("E-mail inválido."), Length(max=255)])
    password = PasswordField("Senha", validators=[DataRequired(REQ), Length(max=128)])
    remember = BooleanField("Manter conectado", default=True)


class RegisterForm(FlaskForm):
    name = StringField("Nome", filters=[strip_filter], validators=[DataRequired(REQ), Length(min=2, max=120)])
    email = EmailField("E-mail", filters=[lower_filter],
                       validators=[DataRequired(REQ), Email("E-mail inválido."), Length(max=255)])
    password = PasswordField("Senha", validators=[DataRequired(REQ), Length(max=128), password_strength])
    confirm = PasswordField("Confirmar senha",
                            validators=[DataRequired(REQ), EqualTo("password", "As senhas não conferem.")])


class ForgotPasswordForm(FlaskForm):
    email = EmailField("E-mail", filters=[lower_filter],
                       validators=[DataRequired(REQ), Email("E-mail inválido."), Length(max=255)])


class ResetPasswordForm(FlaskForm):
    password = PasswordField("Nova senha", validators=[DataRequired(REQ), Length(max=128), password_strength])
    confirm = PasswordField("Confirmar nova senha",
                            validators=[DataRequired(REQ), EqualTo("password", "As senhas não conferem.")])


class ProfileForm(FlaskForm):
    name = StringField("Nome", filters=[strip_filter], validators=[DataRequired(REQ), Length(min=2, max=120)])


class ChangePasswordForm(FlaskForm):
    current_password = PasswordField("Senha atual", validators=[DataRequired(REQ), Length(max=128)])
    password = PasswordField("Nova senha", validators=[DataRequired(REQ), Length(max=128), password_strength])
    confirm = PasswordField("Confirmar nova senha",
                            validators=[DataRequired(REQ), EqualTo("password", "As senhas não conferem.")])


# ---------------------------------------------------------------- devedores
class DebtorForm(FlaskForm):
    full_name = StringField("Nome completo", filters=[strip_filter],
                            validators=[DataRequired(REQ), Length(min=2, max=150)])
    phone = StringField("Telefone", filters=[strip_filter], validators=[DataRequired(REQ), Length(max=20)])
    cpf = StringField("CPF (opcional)", filters=[strip_filter], validators=[Optional(), Length(max=14)])
    description = StringField("Descrição", filters=[strip_filter], validators=[Optional(), Length(max=500)])
    notes = TextAreaField("Observações adicionais", filters=[strip_filter], validators=[Optional(), Length(max=5000)])

    def validate_phone(self, field):
        digits = only_digits(field.data)
        if len(digits) not in (10, 11):
            raise ValidationError("Informe o telefone com DDD (10 ou 11 dígitos).")
        field.data = digits

    def validate_cpf(self, field):
        if field.data:
            if not valid_cpf(field.data):
                raise ValidationError("CPF inválido.")
            field.data = format_cpf(field.data)


class DebtFieldsMixin:
    description = StringField("Descrição do empréstimo", filters=[strip_filter],
                              validators=[Optional(), Length(max=255)])
    amount = MoneyField("Valor emprestado (R$)", filters=[strip_filter], validators=[DataRequired(REQ)])
    loan_date = DateField("Data do empréstimo", validators=[DataRequired("Informe uma data válida.")])
    due_date = DateField("Data prevista para pagamento (opcional)", validators=[Optional()])
    debt_notes = TextAreaField("Observações da dívida", filters=[strip_filter],
                               validators=[Optional(), Length(max=5000)])

    def validate_due_date(self, field):
        if field.data and self.loan_date.data and field.data < self.loan_date.data:
            raise ValidationError("A data prevista não pode ser anterior ao empréstimo.")


class NewDebtorForm(DebtorForm, DebtFieldsMixin):
    """Cadastro de pessoa + primeira dívida, numa tela só."""


class DebtForm(FlaskForm, DebtFieldsMixin):
    pass


# ---------------------------------------------------------------- pagamentos
class PaymentForm(FlaskForm):
    amount = MoneyField("Valor recebido (R$)", filters=[strip_filter], validators=[DataRequired(REQ)])
    paid_on = DateField("Data do pagamento", validators=[DataRequired("Informe uma data válida.")])
    notes = StringField("Observações", filters=[strip_filter], validators=[Optional(), Length(max=500)])
    confirm_overpay = BooleanField("Confirmo que o valor é maior que o saldo devedor")
