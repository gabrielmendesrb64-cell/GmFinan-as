"""GM FINANÇAS — fábrica da aplicação Flask."""
import json
import logging
import os
import sys

import click
from flask import Flask, flash, redirect, render_template, request, url_for
from flask_wtf.csrf import CSRFError
from markupsafe import Markup
from werkzeug.middleware.proxy_fix import ProxyFix

from config import CONFIGS

from .db_setup import db_error_hint as _db_error_hint  # noqa: F401 (usado também pelo gunicorn)
from .extensions import csrf, db, login_manager, migrate
from .utils import format_brl, format_cpf, format_date, format_phone


class ConfigError(RuntimeError):
    pass


def _check_config(app):
    """Impede o sistema de subir em produção com configuração insegura."""
    env = app.config["ENV_NAME"]
    if app.testing:
        return
    uri = app.config.get("SQLALCHEMY_DATABASE_URI")
    if not uri:
        raise ConfigError(
            "DATABASE_URL não foi definida. Configure a URL do seu banco PostgreSQL "
            "no arquivo .env (no computador) ou nas variáveis de ambiente da hospedagem."
        )
    secret = app.config.get("SECRET_KEY")
    if env == "production":
        if not secret or len(secret) < 32:
            raise ConfigError("SECRET_KEY ausente ou curta demais (mínimo 32 caracteres) em produção.")
        if uri.startswith("sqlite"):
            raise ConfigError("SQLite não é permitido em produção: os dados seriam perdidos. Use PostgreSQL.")
    elif not secret:
        raise ConfigError("SECRET_KEY não foi definida. Copie .env.example para .env e preencha.")


def _setup_logging(app):
    handler = logging.StreamHandler(sys.stdout)
    handler.setFormatter(logging.Formatter("%(asctime)s [%(levelname)s] %(name)s: %(message)s"))
    app.logger.handlers = [handler]
    app.logger.setLevel(app.config.get("LOG_LEVEL", "INFO"))
    app.logger.propagate = False


HOSTING_MARKERS = ("RENDER", "RAILWAY_ENVIRONMENT", "FLY_APP_NAME", "DYNO", "K_SERVICE")


def _detect_env():
    """Sem APP_ENV definido: em hospedagens conhecidas assume produção (seguro)."""
    if any(os.environ.get(m) for m in HOSTING_MARKERS):
        return "production"
    return "development"


def create_app(env_name=None):
    env_name = (env_name or os.environ.get("APP_ENV") or _detect_env()).lower()
    app = Flask(__name__)
    app.config.from_object(CONFIGS.get(env_name, CONFIGS["development"]))
    app.config["ENV_NAME"] = env_name

    _setup_logging(app)
    _check_config(app)

    # Por trás do proxy da hospedagem (Render, Railway, Fly, Nginx): confia no
    # cabeçalho X-Forwarded-* para saber o IP real e se a conexão é HTTPS.
    layers = app.config["PROXY_FIX_LAYERS"]
    if layers > 0:
        app.wsgi_app = ProxyFix(app.wsgi_app, x_for=layers, x_proto=layers, x_host=layers, x_port=layers)

    uri = app.config.get("SQLALCHEMY_DATABASE_URI") or ""
    if uri.startswith("postgresql") and ":6543/" in uri:
        opts = dict(app.config.get("SQLALCHEMY_ENGINE_OPTIONS") or {})
        opts["connect_args"] = {**opts.get("connect_args", {}), "prepare_threshold": None}
        app.config["SQLALCHEMY_ENGINE_OPTIONS"] = opts

    db.init_app(app)
    migrate.init_app(app, db, compare_type=True, render_as_batch=True)
    csrf.init_app(app)
    login_manager.init_app(app)
    login_manager.login_view = "auth.login"
    login_manager.login_message = "Entre na sua conta para acessar esta página."
    login_manager.login_message_category = "info"
    login_manager.session_protection = "strong"

    from .models import User

    @login_manager.user_loader
    def load_user(token):
        if not token:
            return None
        return db.session.scalar(db.select(User).where(User.session_token == token))

    from . import admin, auth, debtors, main, reports

    app.register_blueprint(auth.bp)
    app.register_blueprint(main.bp)
    app.register_blueprint(debtors.bp)
    app.register_blueprint(reports.bp)
    app.register_blueprint(admin.bp)

    _register_security(app)
    _register_template_helpers(app)
    _register_errors(app)
    _register_cli(app)
    return app


def _register_security(app):
    from .security import apply_security_headers

    @app.before_request
    def force_https():
        if app.config.get("FORCE_HTTPS") and not request.is_secure and request.path != "/healthz":
            url = request.url.replace("http://", "https://", 1)
            return redirect(url, code=301)
        return None

    app.after_request(apply_security_headers)


def _register_template_helpers(app):
    app.jinja_env.filters["brl"] = format_brl
    app.jinja_env.filters["data"] = format_date
    app.jinja_env.filters["cpf"] = format_cpf
    app.jinja_env.filters["telefone"] = format_phone

    @app.template_filter("tojson_safe")
    def tojson_safe(value):
        # JSON para <script type="application/json"> sem risco de quebrar o HTML.
        text = json.dumps(value, ensure_ascii=False)
        text = text.replace("<", "\\u003c").replace(">", "\\u003e").replace("&", "\\u0026")
        return Markup(text)

    @app.context_processor
    def inject_globals():
        return {"APP_NAME": app.config["APP_NAME"], "ALLOW_REGISTRATION": app.config["ALLOW_REGISTRATION"]}


def _register_errors(app):
    def render_error(code, title, message):
        return render_template("errors/error.html", code=code, title=title, message=message), code

    @app.errorhandler(400)
    def bad_request(e):
        return render_error(400, "Requisição inválida", "Os dados enviados não puderam ser processados.")

    @app.errorhandler(CSRFError)
    def csrf_error(e):
        flash("Sua sessão expirou ou o formulário é inválido. Tente novamente.", "error")
        return redirect(request.referrer if request.referrer and request.referrer.startswith(request.host_url)
                        else url_for("auth.login"))

    @app.errorhandler(403)
    def forbidden(e):
        return render_error(403, "Acesso negado", "Você não tem permissão para acessar esta página.")

    @app.errorhandler(404)
    def not_found(e):
        return render_error(404, "Página não encontrada", "O endereço não existe ou o registro não está disponível.")

    @app.errorhandler(405)
    def not_allowed(e):
        return render_error(405, "Ação não permitida", "Esta ação não pode ser feita desta forma.")

    @app.errorhandler(429)
    def too_many(e):
        return render_error(429, "Muitas tentativas", "Aguarde alguns minutos e tente novamente.")

    @app.errorhandler(500)
    def server_error(e):
        db.session.rollback()
        return render_error(500, "Erro interno", "Algo deu errado. Nenhum dado foi perdido; tente novamente.")

    @app.errorhandler(Exception)
    def unhandled(e):
        from werkzeug.exceptions import HTTPException

        from sqlalchemy.exc import InterfaceError, OperationalError, ProgrammingError

        if isinstance(e, HTTPException):
            return e
        try:
            db.session.rollback()
        except Exception:  # noqa: BLE001
            pass
        if isinstance(e, (OperationalError, InterfaceError)):
            hint = _db_error_hint(str(e))
            app.logger.error("Sem conexão com o banco de dados. %s", hint)
            return render_error(503, "Banco de dados indisponível",
                                "Não foi possível conectar ao banco de dados agora. "
                                "Se você é o administrador, veja o log da hospedagem para a causa.")
        if isinstance(e, ProgrammingError) and "does not exist" in str(e).lower():
            app.logger.error(
                "CAUSA: falta uma tabela/coluna no banco (%s). Reinicie o serviço na hospedagem: "
                "a preparação automática recria o que faltar sem apagar dados.",
                str(getattr(e, "orig", e)).splitlines()[0][:200],
            )
            return render_error(503, "Sistema em manutenção",
                                "O banco de dados está sendo preparado. Tente novamente em alguns minutos.")
        # Registra o erro completo no log do servidor, mas mostra ao usuário
        # apenas uma mensagem genérica (sem detalhes internos).
        app.logger.exception("Erro não tratado em %s %s", request.method, request.path)
        return render_error(500, "Erro interno", "Algo deu errado. Nenhum dado foi perdido; tente novamente.")


def _register_cli(app):
    from .models import User

    @app.cli.command("create-admin")
    @click.option("--email", prompt="E-mail do administrador")
    @click.option("--name", prompt="Nome")
    @click.password_option("--password", prompt="Senha (mín. 8 caracteres, letras e números)")
    def create_admin(email, name, password):
        """Cria (ou promove) um usuário administrador."""
        import re

        email = email.strip().lower()
        if len(password) < 8 or not re.search(r"[A-Za-z]", password) or not re.search(r"\d", password):
            raise click.ClickException("Senha fraca: use 8+ caracteres com letras e números.")
        user = db.session.scalar(db.select(User).where(User.email == email))
        if user:
            user.is_admin = True
            user.is_active_account = True
            user.set_password(password)
            msg = f"Usuário {email} promovido a administrador e senha atualizada."
        else:
            user = User(name=name.strip(), email=email, is_admin=True)
            user.set_password(password)
            db.session.add(user)
            msg = f"Administrador {email} criado com sucesso."
        db.session.commit()
        click.echo(msg)

    @app.cli.command("ensure-admin")
    def ensure_admin():
        """Cria a conta do dono a partir de ADMIN_EMAIL/ADMIN_PASSWORD — só na primeira vez."""
        from .db_setup import ensure_admin_account

        ensure_admin_account(click.echo)

    @app.cli.command("prepare-db")
    def prepare_db():
        """Prepara o banco: migrations + tabelas/índices faltantes + verificação + admin.

        Seguro para rodar quantas vezes quiser: nunca apaga dados.
        """
        from .db_setup import DatabaseSetupError, prepare_database

        try:
            prepare_database(app, click.echo)
        except DatabaseSetupError as exc:
            raise click.ClickException(str(exc)) from None
        click.echo("Banco pronto.")

    @app.cli.command("reset-password")
    @click.option("--email", prompt="E-mail do usuário")
    @click.password_option("--password", prompt="Nova senha")
    def reset_password_cmd(email, password):
        """Troca a senha de um usuário pelo terminal (emergência)."""
        user = db.session.scalar(db.select(User).where(User.email == email.strip().lower()))
        if not user:
            raise click.ClickException("Usuário não encontrado.")
        if len(password) < 8:
            raise click.ClickException("Senha muito curta.")
        user.set_password(password)
        db.session.commit()
        click.echo("Senha alterada. Todas as sessões desse usuário foram encerradas.")

    @app.cli.command("check-db")
    def check_db():
        """Testa a conexão com o banco de dados."""
        db.session.execute(db.text("SELECT 1"))
        url = db.engine.url
        click.echo(f"Conexão OK: {url.get_backend_name()} em {url.host or 'arquivo local'} / {url.database}")
