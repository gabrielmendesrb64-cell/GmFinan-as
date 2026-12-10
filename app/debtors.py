"""Pessoas que me devem, dívidas e pagamentos."""
from flask import Blueprint, current_app, flash, redirect, render_template, request, url_for
from flask_login import current_user, login_required

from .extensions import db
from .forms import DebtForm, DebtorForm, NewDebtorForm, PaymentForm
from .models import Debt, Debtor, Payment
from .security import owned_or_404
from .services import SORT_OPTIONS, STATUS_OPTIONS, list_debtors
from .utils import format_brl, today_local

bp = Blueprint("debtors", __name__)


@bp.before_request
@login_required
def _require_login():
    """Todas as rotas deste módulo exigem login."""


def _list_args():
    status = request.args.get("status", "todas")
    sort = request.args.get("ordem", "maior")
    return {
        "q": (request.args.get("q") or "").strip()[:100],
        "status": status if status in STATUS_OPTIONS else "todas",
        "ordem": sort if sort in SORT_OPTIONS else "maior",
    }


# ------------------------------------------------------------------ pessoas
@bp.route("/pessoas")
def index():
    args = _list_args()
    page = request.args.get("page", 1, type=int) or 1
    result = list_debtors(current_user.id, args["q"], args["status"], args["ordem"], page=page)
    return render_template(
        "debtors/index.html", page=result, args=args,
        sort_options=SORT_OPTIONS, status_options=STATUS_OPTIONS, today=today_local(),
    )


@bp.route("/pessoas/nova", methods=["GET", "POST"])
def create():
    form = NewDebtorForm()
    if request.method == "GET":
        form.loan_date.data = today_local()
    if form.validate_on_submit():
        debtor = Debtor(
            user_id=current_user.id, full_name=form.full_name.data, phone=form.phone.data,
            cpf=form.cpf.data or None, description=form.description.data or None, notes=form.notes.data or None,
        )
        debt = Debt(
            user_id=current_user.id, debtor=debtor, description=form.description.data or None,
            amount=form.amount.decimal, loan_date=form.loan_date.data, due_date=form.due_date.data,
            notes=form.debt_notes.data or None,
        )
        db.session.add_all([debtor, debt])
        db.session.commit()
        current_app.logger.info("Devedor %s cadastrado (usuário %s).", debtor.id, current_user.id)
        flash(f"{debtor.full_name} cadastrado(a) com sucesso.", "success")
        return redirect(url_for("debtors.detail", debtor_id=debtor.id))
    return render_template("debtors/form.html", form=form, mode="create")


@bp.route("/pessoas/<int:debtor_id>")
def detail(debtor_id):
    debtor = owned_or_404(Debtor, debtor_id)
    return render_template("debtors/detail.html", debtor=debtor, today=today_local())


@bp.route("/pessoas/<int:debtor_id>/editar", methods=["GET", "POST"])
def edit(debtor_id):
    debtor = owned_or_404(Debtor, debtor_id)
    form = DebtorForm(obj=debtor)
    if form.validate_on_submit():
        debtor.full_name = form.full_name.data
        debtor.phone = form.phone.data
        debtor.cpf = form.cpf.data or None
        debtor.description = form.description.data or None
        debtor.notes = form.notes.data or None
        db.session.commit()
        flash("Dados atualizados.", "success")
        return redirect(url_for("debtors.detail", debtor_id=debtor.id))
    return render_template("debtors/form.html", form=form, mode="edit", debtor=debtor)


@bp.route("/pessoas/<int:debtor_id>/excluir", methods=["POST"])
def delete(debtor_id):
    debtor = owned_or_404(Debtor, debtor_id)
    name = debtor.full_name
    db.session.delete(debtor)
    db.session.commit()
    current_app.logger.info("Devedor %s excluído (usuário %s).", debtor_id, current_user.id)
    flash(f"Cadastro de {name} excluído, junto com dívidas e pagamentos.", "success")
    return redirect(url_for("debtors.index"))


# ------------------------------------------------------------------ dívidas
@bp.route("/pessoas/<int:debtor_id>/dividas/nova", methods=["GET", "POST"])
def new_debt(debtor_id):
    debtor = owned_or_404(Debtor, debtor_id)
    form = DebtForm()
    if request.method == "GET":
        form.loan_date.data = today_local()
    if form.validate_on_submit():
        debt = Debt(
            user_id=current_user.id, debtor=debtor, description=form.description.data or None,
            amount=form.amount.decimal, loan_date=form.loan_date.data, due_date=form.due_date.data,
            notes=form.debt_notes.data or None,
        )
        db.session.add(debt)
        db.session.commit()
        flash("Novo empréstimo registrado.", "success")
        return redirect(url_for("debtors.detail", debtor_id=debtor.id))
    return render_template("debtors/debt_form.html", form=form, debtor=debtor, debt=None)


@bp.route("/dividas/<int:debt_id>/editar", methods=["GET", "POST"])
def edit_debt(debt_id):
    debt = owned_or_404(Debt, debt_id)
    form = DebtForm(obj=debt)
    if request.method == "GET":
        form.amount.data = format_brl(debt.amount, symbol=False)
        form.debt_notes.data = debt.notes
    if form.validate_on_submit():
        debt.description = form.description.data or None
        debt.amount = form.amount.decimal
        debt.loan_date = form.loan_date.data
        debt.due_date = form.due_date.data
        debt.notes = form.debt_notes.data or None
        db.session.flush()
        debt.recalculate_status()
        db.session.commit()
        flash("Empréstimo atualizado. Saldo recalculado.", "success")
        return redirect(url_for("debtors.detail", debtor_id=debt.debtor_id))
    return render_template("debtors/debt_form.html", form=form, debtor=debt.debtor, debt=debt)


@bp.route("/dividas/<int:debt_id>/excluir", methods=["POST"])
def delete_debt(debt_id):
    debt = owned_or_404(Debt, debt_id)
    debtor_id = debt.debtor_id
    db.session.delete(debt)
    db.session.commit()
    flash("Empréstimo excluído, junto com seus pagamentos.", "success")
    return redirect(url_for("debtors.detail", debtor_id=debtor_id))


# ------------------------------------------------------------------ pagamentos
def _validate_payment(form, debt, balance_before):
    """Validações extras. Retorna (ok, precisa_confirmar_excesso)."""
    ok = True
    today = today_local()
    if form.paid_on.data and form.paid_on.data > today:
        form.paid_on.errors.append("A data do pagamento não pode estar no futuro.")
        ok = False
    if form.paid_on.data and form.paid_on.data < debt.loan_date:
        form.paid_on.errors.append("O pagamento não pode ser anterior à data do empréstimo.")
        ok = False
    needs_confirm = form.amount.decimal is not None and form.amount.decimal > balance_before
    if ok and needs_confirm and not form.confirm_overpay.data:
        ok = False
    return ok, needs_confirm


@bp.route("/dividas/<int:debt_id>/pagamentos/novo", methods=["GET", "POST"])
def new_payment(debt_id):
    debt = owned_or_404(Debt, debt_id)
    form = PaymentForm()
    balance = debt.balance
    full = request.args.get("total") == "1"
    if request.method == "GET":
        form.paid_on.data = today_local()
        if full and balance > 0:
            form.amount.data = format_brl(balance, symbol=False)
            form.notes.data = "Pagamento total (quitação)"

    needs_confirm = False
    if form.validate_on_submit():
        ok, needs_confirm = _validate_payment(form, debt, balance)
        if ok:
            payment = Payment(
                user_id=current_user.id, debt=debt, amount=form.amount.decimal,
                paid_on=form.paid_on.data, notes=form.notes.data or None,
            )
            db.session.add(payment)
            db.session.flush()
            debt.recalculate_status()
            db.session.commit()
            current_app.logger.info("Pagamento %s registrado (usuário %s).", payment.id, current_user.id)
            if debt.status == Debt.STATUS_PAID:
                flash("Pagamento registrado. Dívida QUITADA! 🎉", "success")
            else:
                flash(f"Pagamento registrado. Saldo restante: {format_brl(debt.balance)}.", "success")
            return redirect(url_for("debtors.detail", debtor_id=debt.debtor_id))
    elif request.method == "POST":
        needs_confirm = form.amount.decimal is not None and form.amount.decimal > balance

    return render_template("payments/form.html", form=form, debt=debt, balance=balance,
                           needs_confirm=needs_confirm, payment=None)


@bp.route("/pagamentos/<int:payment_id>/editar", methods=["GET", "POST"])
def edit_payment(payment_id):
    payment = owned_or_404(Payment, payment_id)
    debt = payment.debt
    balance = debt.balance + payment.amount  # saldo sem este pagamento
    form = PaymentForm(obj=payment)
    if request.method == "GET":
        form.amount.data = format_brl(payment.amount, symbol=False)

    needs_confirm = False
    if form.validate_on_submit():
        ok, needs_confirm = _validate_payment(form, debt, balance)
        if ok:
            payment.amount = form.amount.decimal
            payment.paid_on = form.paid_on.data
            payment.notes = form.notes.data or None
            db.session.flush()
            debt.recalculate_status()
            db.session.commit()
            flash("Pagamento atualizado. Saldo recalculado.", "success")
            return redirect(url_for("debtors.detail", debtor_id=debt.debtor_id))
    elif request.method == "POST":
        needs_confirm = form.amount.decimal is not None and form.amount.decimal > balance

    return render_template("payments/form.html", form=form, debt=debt, balance=balance,
                           needs_confirm=needs_confirm, payment=payment)


@bp.route("/pagamentos/<int:payment_id>/excluir", methods=["POST"])
def delete_payment(payment_id):
    payment = owned_or_404(Payment, payment_id)
    debt = payment.debt
    db.session.delete(payment)
    db.session.flush()
    db.session.expire(debt, ["payments"])
    debt.recalculate_status()
    db.session.commit()
    flash("Pagamento excluído. Saldo recalculado.", "success")
    return redirect(url_for("debtors.detail", debtor_id=debt.debtor_id))
