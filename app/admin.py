"""Área do administrador: gerencia CONTAS, nunca vê dados financeiros de outros usuários."""
from functools import wraps

from flask import Blueprint, abort, flash, redirect, render_template, url_for
from flask_login import current_user, login_required

from .extensions import db
from .models import User, new_session_token

bp = Blueprint("admin", __name__, url_prefix="/admin")


def admin_required(view):
    @wraps(view)
    @login_required
    def wrapper(*args, **kwargs):
        if not current_user.is_admin:
            abort(403)
        return view(*args, **kwargs)
    return wrapper


@bp.route("/usuarios")
@admin_required
def users():
    users_ = db.session.scalars(db.select(User).order_by(User.created_at.asc())).all()
    return render_template("admin/users.html", users=users_)


@bp.route("/usuarios/<int:user_id>/ativo", methods=["POST"])
@admin_required
def toggle_active(user_id):
    user = db.session.get(User, user_id) or abort(404)
    if user.id == current_user.id:
        flash("Você não pode desativar a sua própria conta.", "error")
        return redirect(url_for("admin.users"))
    user.is_active_account = not user.is_active_account
    if not user.is_active_account:
        user.session_token = new_session_token()  # derruba as sessões abertas
    db.session.commit()
    flash(f"Conta de {user.email} {'ativada' if user.is_active_account else 'desativada'}.", "success")
    return redirect(url_for("admin.users"))
