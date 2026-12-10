"""Segurança: limite de tentativas, tokens de recuperação, cabeçalhos HTTP."""
from datetime import timedelta

from flask import abort, current_app, request
from flask_login import current_user
from itsdangerous import BadSignature, SignatureExpired, URLSafeTimedSerializer

from .extensions import db
from .models import LoginAttempt, User, utcnow

# Hash "falso" usado quando o e-mail não existe: assim o tempo de resposta é
# parecido e um atacante não descobre quais e-mails estão cadastrados.
_DUMMY_HASH = None


def dummy_password_check(password):
    global _DUMMY_HASH
    from werkzeug.security import check_password_hash, generate_password_hash

    if _DUMMY_HASH is None:
        _DUMMY_HASH = generate_password_hash("senha-inexistente-123", method="scrypt")
    check_password_hash(_DUMMY_HASH, password or "")


def client_ip():
    # Com ProxyFix configurado, remote_addr já é o IP real do visitante.
    return (request.remote_addr or "0.0.0.0")[:64]


# ------------------------------------------------------------ limite de tentativas
def _window_start():
    return utcnow() - timedelta(minutes=current_app.config["LOGIN_LOCK_MINUTES"])


def is_login_blocked(email):
    """True se houver tentativas erradas demais recentes para o e-mail ou o IP."""
    since = _window_start()
    ip = client_ip()
    failures_email = db.session.scalar(
        db.select(db.func.count(LoginAttempt.id)).where(
            LoginAttempt.kind == "login", LoginAttempt.success.is_(False),
            LoginAttempt.email == email, LoginAttempt.created_at >= since,
        )
    )
    if failures_email >= current_app.config["LOGIN_MAX_ATTEMPTS"]:
        return True
    failures_ip = db.session.scalar(
        db.select(db.func.count(LoginAttempt.id)).where(
            LoginAttempt.kind == "login", LoginAttempt.success.is_(False),
            LoginAttempt.ip_address == ip, LoginAttempt.created_at >= since,
        )
    )
    return failures_ip >= current_app.config["LOGIN_MAX_ATTEMPTS_PER_IP"]


def record_attempt(email, success, kind="login"):
    db.session.add(LoginAttempt(email=email[:255], ip_address=client_ip(), success=success, kind=kind))
    if success and kind == "login":
        # Login correto zera o contador daquele e-mail.
        db.session.execute(
            db.delete(LoginAttempt).where(
                LoginAttempt.email == email, LoginAttempt.kind == "login", LoginAttempt.success.is_(False)
            )
        )
    # Faxina: apaga registros com mais de 2 dias.
    db.session.execute(db.delete(LoginAttempt).where(LoginAttempt.created_at < utcnow() - timedelta(days=2)))
    db.session.commit()


def reset_requests_exceeded(email):
    """No máximo 3 pedidos de recuperação por e-mail e 10 por IP a cada hora."""
    since = utcnow() - timedelta(hours=1)
    by_email = db.session.scalar(
        db.select(db.func.count(LoginAttempt.id)).where(
            LoginAttempt.kind == "reset", LoginAttempt.email == email, LoginAttempt.created_at >= since
        )
    )
    by_ip = db.session.scalar(
        db.select(db.func.count(LoginAttempt.id)).where(
            LoginAttempt.kind == "reset", LoginAttempt.ip_address == client_ip(), LoginAttempt.created_at >= since
        )
    )
    return by_email >= 3 or by_ip >= 10


# ------------------------------------------------------------ recuperação de senha
def _serializer():
    return URLSafeTimedSerializer(current_app.config["SECRET_KEY"], salt="gmf-password-reset")


def make_reset_token(user):
    # O token inclui um pedaço do session_token: depois que a senha é trocada,
    # o session_token muda e o link antigo deixa de funcionar (uso único).
    return _serializer().dumps({"uid": user.id, "st": user.session_token[:16]})


def verify_reset_token(token):
    max_age = current_app.config["PASSWORD_RESET_HOURS"] * 3600
    try:
        data = _serializer().loads(token, max_age=max_age)
    except (SignatureExpired, BadSignature):
        return None
    if not isinstance(data, dict):
        return None
    user = db.session.get(User, data.get("uid"))
    if not user or not user.is_active or user.session_token[:16] != data.get("st"):
        return None
    return user


# ------------------------------------------------------------ helpers de acesso
def owned_or_404(model, obj_id):
    """Busca um registro SOMENTE se pertencer ao usuário logado.

    Se o registro for de outra pessoa, responde 404 (nem confirma que existe).
    """
    obj = db.session.scalar(db.select(model).where(model.id == obj_id, model.user_id == current_user.id))
    if obj is None:
        abort(404)
    return obj


CSP = (
    "default-src 'self'; "
    "img-src 'self' data:; "
    "font-src 'self'; "
    "style-src 'self'; "
    "script-src 'self'; "
    "connect-src 'self'; "
    "object-src 'none'; "
    "base-uri 'self'; "
    "form-action 'self'; "
    "frame-ancestors 'none'"
)


def apply_security_headers(response):
    response.headers.setdefault("Content-Security-Policy", CSP)
    response.headers.setdefault("X-Content-Type-Options", "nosniff")
    response.headers.setdefault("X-Frame-Options", "DENY")
    response.headers.setdefault("Referrer-Policy", "strict-origin-when-cross-origin")
    response.headers.setdefault("Permissions-Policy", "camera=(), microphone=(), geolocation=()")
    response.headers.setdefault("Cross-Origin-Opener-Policy", "same-origin")
    if current_app.config.get("FORCE_HTTPS"):
        response.headers.setdefault("Strict-Transport-Security", "max-age=31536000; includeSubDomains")
    # Páginas com dados financeiros não devem ficar em cache do navegador/proxy.
    if not request.path.startswith("/static/"):
        response.headers.setdefault("Cache-Control", "no-store")
    return response
