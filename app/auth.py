"""Rotas de autenticação: login, cadastro, logout, recuperação e troca de senha."""
from urllib.parse import urlsplit

from flask import Blueprint, current_app, flash, redirect, render_template, request, session, url_for
from flask_login import current_user, login_required, login_user, logout_user

from .email import mail_configured, send_email
from .extensions import db
from .forms import ChangePasswordForm, ForgotPasswordForm, LoginForm, ProfileForm, RegisterForm, ResetPasswordForm
from .models import User, utcnow
from .security import (
    dummy_password_check, is_login_blocked, make_reset_token, record_attempt,
    reset_requests_exceeded, verify_reset_token,
)

bp = Blueprint("auth", __name__)


def _safe_next(target):
    """Só aceita redirecionar para páginas do próprio sistema (evita open redirect)."""
    if not target:
        return None
    parts = urlsplit(target)
    if parts.scheme or parts.netloc or not target.startswith("/") or target.startswith("//"):
        return None
    return target


@bp.route("/login", methods=["GET", "POST"])
def login():
    if current_user.is_authenticated:
        return redirect(url_for("main.dashboard"))
    form = LoginForm()
    if form.validate_on_submit():
        email = form.email.data
        if is_login_blocked(email):
            minutes = current_app.config["LOGIN_LOCK_MINUTES"]
            flash(f"Muitas tentativas sem sucesso. Aguarde {minutes} minutos e tente novamente.", "error")
            current_app.logger.warning("Login bloqueado temporariamente por excesso de tentativas.")
            return render_template("auth/login.html", form=form), 429

        user = db.session.scalar(db.select(User).where(User.email == email))
        if user is None:
            dummy_password_check(form.password.data)
            ok = False
        else:
            ok = user.check_password(form.password.data)

        if ok and not user.is_active:
            flash("Esta conta está desativada. Fale com o administrador.", "error")
            return render_template("auth/login.html", form=form), 403

        record_attempt(email, success=ok)
        if not ok:
            flash("E-mail ou senha incorretos.", "error")
            return render_template("auth/login.html", form=form), 401

        session.clear()  # evita fixação de sessão
        login_user(user, remember=form.remember.data)
        session.permanent = True
        user.last_login_at = utcnow()
        db.session.commit()
        current_app.logger.info("Login realizado (usuário %s).", user.id)
        return redirect(_safe_next(request.args.get("next")) or url_for("main.dashboard"))
    return render_template("auth/login.html", form=form)


@bp.route("/cadastro", methods=["GET", "POST"])
def register():
    if current_user.is_authenticated:
        return redirect(url_for("main.dashboard"))
    first_user = db.session.scalar(db.select(db.func.count(User.id))) == 0
    if not current_app.config["ALLOW_REGISTRATION"] and not first_user:
        flash("O cadastro de novas contas está desativado.", "info")
        return redirect(url_for("auth.login"))

    form = RegisterForm()
    if form.validate_on_submit():
        exists = db.session.scalar(db.select(User.id).where(User.email == form.email.data))
        if exists:
            form.email.errors.append("Este e-mail já está cadastrado.")
        else:
            user = User(name=form.name.data, email=form.email.data, is_admin=first_user)
            user.set_password(form.password.data)
            db.session.add(user)
            db.session.commit()
            current_app.logger.info("Nova conta criada (usuário %s).", user.id)
            session.clear()
            login_user(user)
            session.permanent = True
            msg = "Conta criada com sucesso. Bem-vindo ao GM FINANÇAS!"
            if first_user:
                msg += " Você é o administrador do sistema."
            flash(msg, "success")
            return redirect(url_for("main.dashboard"))
    return render_template("auth/register.html", form=form, first_user=first_user)


@bp.route("/logout", methods=["POST"])
@login_required
def logout():
    logout_user()
    session.clear()
    flash("Você saiu do sistema.", "info")
    return redirect(url_for("auth.login"))


@bp.route("/esqueci-senha", methods=["GET", "POST"])
def forgot_password():
    form = ForgotPasswordForm()
    if form.validate_on_submit():
        email = form.email.data
        generic = ("Se este e-mail estiver cadastrado, você receberá um link para criar uma nova senha "
                   "em alguns minutos. Verifique também a caixa de spam.")
        if reset_requests_exceeded(email):
            flash(generic, "info")
            return redirect(url_for("auth.login"))
        record_attempt(email, success=True, kind="reset")

        user = db.session.scalar(db.select(User).where(User.email == email))
        if user and user.is_active:
            token = make_reset_token(user)
            base = current_app.config.get("APP_BASE_URL")
            path = url_for("auth.reset_password", token=token)
            link = f"{base}{path}" if base else url_for("auth.reset_password", token=token, _external=True)
            hours = current_app.config["PASSWORD_RESET_HOURS"]
            text = (
                f"Olá, {user.first_name}!\n\n"
                f"Recebemos um pedido para redefinir sua senha no GM FINANÇAS.\n"
                f"Acesse o link abaixo (válido por {hours} hora(s) e para um único uso):\n\n{link}\n\n"
                f"Se não foi você, ignore este e-mail. Sua senha continua a mesma."
            )
            html = render_template("auth/email_reset.html", user=user, link=link, hours=hours)
            sent = send_email(user.email, "GM FINANÇAS — Redefinição de senha", text, html)
            if not sent and current_app.debug:
                # Somente em desenvolvimento: mostra o link no terminal.
                current_app.logger.warning("[DESENVOLVIMENTO] Link de redefinição de senha: %s", link)
        if not mail_configured() and current_app.debug:
            flash("SMTP não configurado: em desenvolvimento o link aparece no terminal.", "info")
        flash(generic, "info")
        return redirect(url_for("auth.login"))
    return render_template("auth/forgot.html", form=form)


@bp.route("/redefinir-senha/<token>", methods=["GET", "POST"])
def reset_password(token):
    user = verify_reset_token(token)
    if user is None:
        flash("Link inválido ou expirado. Solicite uma nova redefinição.", "error")
        return redirect(url_for("auth.forgot_password"))
    form = ResetPasswordForm()
    if form.validate_on_submit():
        user.set_password(form.password.data)  # também invalida sessões antigas e o link
        db.session.commit()
        current_app.logger.info("Senha redefinida (usuário %s).", user.id)
        logout_user()
        session.clear()
        flash("Senha alterada com sucesso. Entre com a nova senha.", "success")
        return redirect(url_for("auth.login"))
    return render_template("auth/reset.html", form=form)


@bp.route("/perfil", methods=["GET", "POST"])
@login_required
def profile():
    profile_form = ProfileForm(prefix="p", obj=current_user)
    pwd_form = ChangePasswordForm(prefix="s")

    if request.method == "POST" and "p-name" in request.form and profile_form.validate_on_submit():
        current_user.name = profile_form.name.data
        db.session.commit()
        flash("Perfil atualizado.", "success")
        return redirect(url_for("auth.profile"))

    if request.method == "POST" and "s-password" in request.form and pwd_form.validate_on_submit():
        if not current_user.check_password(pwd_form.current_password.data):
            pwd_form.current_password.errors.append("Senha atual incorreta.")
        else:
            current_user.set_password(pwd_form.password.data)
            db.session.commit()
            # O session_token mudou: renovamos o login apenas neste aparelho.
            login_user(current_user._get_current_object())
            flash("Senha alterada. As sessões em outros aparelhos foram encerradas.", "success")
            return redirect(url_for("auth.profile"))

    return render_template("auth/profile.html", profile_form=profile_form, pwd_form=pwd_form)
