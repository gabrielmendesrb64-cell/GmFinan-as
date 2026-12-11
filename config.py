"""
Configurações do GM FINANÇAS.

Todas as credenciais vêm de VARIÁVEIS DE AMBIENTE (arquivo .env no computador
ou painel "Environment" da hospedagem). Nada de senha escrita no código.
"""
import os
from datetime import timedelta

from dotenv import load_dotenv

BASE_DIR = os.path.abspath(os.path.dirname(__file__))
load_dotenv(os.path.join(BASE_DIR, ".env"))


def _bool(name, default=False):
    value = os.environ.get(name)
    if value is None:
        return default
    return value.strip().lower() in ("1", "true", "yes", "sim", "on")


def normalize_database_url(url):
    """Ajusta URLs vindas das hospedagens para o driver correto.

    - Render/Heroku/Railway às vezes entregam "postgres://", que o SQLAlchemy
      não aceita mais. Convertemos para "postgresql+psycopg://" (psycopg 3).
    - "mysql://" vira "mysql+pymysql://" (caso você troque para MySQL).
    """
    if not url:
        return url
    # Uma URL nunca tem espaços: se alguém colar texto junto por engano
    # (ex.: "...postgres  minha anotação"), usamos só a URL.
    url = url.strip().split()[0] if url.strip() else ""
    if url.startswith("postgres://"):
        url = "postgresql+psycopg://" + url[len("postgres://"):]
    elif url.startswith("postgresql://"):
        url = "postgresql+psycopg://" + url[len("postgresql://"):]
    elif url.startswith("mysql://"):
        url = "mysql+pymysql://" + url[len("mysql://"):]
    return url


class Config:
    APP_NAME = "GM FINANÇAS"
    ENV_NAME = os.environ.get("APP_ENV", "development").lower()

    SECRET_KEY = os.environ.get("SECRET_KEY")

    SQLALCHEMY_DATABASE_URI = normalize_database_url(os.environ.get("DATABASE_URL"))
    SQLALCHEMY_TRACK_MODIFICATIONS = False
    SQLALCHEMY_ENGINE_OPTIONS = {
        # Testa a conexão antes de usar: evita erros quando o banco na nuvem
        # derruba conexões ociosas.
        "pool_pre_ping": True,
        "pool_recycle": 280,
    }

    # Sessão / cookies
    PERMANENT_SESSION_LIFETIME = timedelta(hours=int(os.environ.get("SESSION_HOURS", "8")))
    REMEMBER_COOKIE_DURATION = timedelta(days=int(os.environ.get("REMEMBER_DAYS", "365")))
    SESSION_COOKIE_HTTPONLY = True
    SESSION_COOKIE_SAMESITE = "Lax"
    REMEMBER_COOKIE_HTTPONLY = True
    REMEMBER_COOKIE_SAMESITE = "Lax"
    SESSION_COOKIE_NAME = "gmf_session"

    # CSRF (Flask-WTF)
    WTF_CSRF_TIME_LIMIT = 60 * 60 * 8

    # Segurança de login
    LOGIN_MAX_ATTEMPTS = int(os.environ.get("LOGIN_MAX_ATTEMPTS", "5"))
    LOGIN_LOCK_MINUTES = int(os.environ.get("LOGIN_LOCK_MINUTES", "15"))
    LOGIN_MAX_ATTEMPTS_PER_IP = int(os.environ.get("LOGIN_MAX_ATTEMPTS_PER_IP", "30"))
    PASSWORD_RESET_HOURS = int(os.environ.get("PASSWORD_RESET_HOURS", "1"))
    ALLOW_REGISTRATION = _bool("ALLOW_REGISTRATION", False)

    # Endereço público (usado nos links do e-mail de recuperação)
    APP_BASE_URL = (os.environ.get("APP_BASE_URL") or "").rstrip("/")
    APP_TIMEZONE = os.environ.get("APP_TIMEZONE", "America/Sao_Paulo")

    # E-mail (SMTP)
    MAIL_SERVER = os.environ.get("MAIL_SERVER")
    MAIL_PORT = int(os.environ.get("MAIL_PORT", "587"))
    MAIL_USE_TLS = _bool("MAIL_USE_TLS", True)
    MAIL_USE_SSL = _bool("MAIL_USE_SSL", False)
    MAIL_USERNAME = os.environ.get("MAIL_USERNAME")
    MAIL_PASSWORD = os.environ.get("MAIL_PASSWORD")
    MAIL_DEFAULT_SENDER = os.environ.get("MAIL_DEFAULT_SENDER") or os.environ.get("MAIL_USERNAME")

    # Quantas camadas de proxy (Render/Railway/Fly/Nginx) há na frente do app.
    PROXY_FIX_LAYERS = int(os.environ.get("PROXY_FIX_LAYERS", "1"))

    LOG_LEVEL = os.environ.get("LOG_LEVEL", "INFO").upper()
    TESTING = False
    DEBUG = False


class DevelopmentConfig(Config):
    DEBUG = _bool("FLASK_DEBUG", True)
    SESSION_COOKIE_SECURE = _bool("SESSION_COOKIE_SECURE", False)
    REMEMBER_COOKIE_SECURE = SESSION_COOKIE_SECURE
    FORCE_HTTPS = False


class ProductionConfig(Config):
    SESSION_COOKIE_SECURE = True
    REMEMBER_COOKIE_SECURE = True
    FORCE_HTTPS = _bool("FORCE_HTTPS", True)
    PREFERRED_URL_SCHEME = "https"


class TestingConfig(Config):
    TESTING = True
    SECRET_KEY = "chave-apenas-para-testes-automatizados"
    SQLALCHEMY_DATABASE_URI = normalize_database_url(
        os.environ.get("TEST_DATABASE_URL", "sqlite:///:memory:")
    )
    SQLALCHEMY_ENGINE_OPTIONS = (
        {"poolclass": __import__("sqlalchemy.pool", fromlist=["StaticPool"]).StaticPool,
         "connect_args": {"check_same_thread": False}}
        if SQLALCHEMY_DATABASE_URI.startswith("sqlite") else {"pool_pre_ping": True}
    )
    WTF_CSRF_ENABLED = False
    SESSION_COOKIE_SECURE = False
    REMEMBER_COOKIE_SECURE = False
    FORCE_HTTPS = False
    MAIL_SERVER = None
    ALLOW_REGISTRATION = True


CONFIGS = {
    "development": DevelopmentConfig,
    "production": ProductionConfig,
    "testing": TestingConfig,
}
