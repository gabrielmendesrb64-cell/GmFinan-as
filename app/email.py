"""Envio de e-mails via SMTP (Gmail, Outlook, Brevo, SendGrid, Mailgun...)."""
import smtplib
import ssl
from email.message import EmailMessage

from flask import current_app


def mail_configured():
    cfg = current_app.config
    return bool(cfg.get("MAIL_SERVER") and cfg.get("MAIL_DEFAULT_SENDER"))


def send_email(to, subject, text_body, html_body=None):
    """Envia um e-mail. Retorna True/False — nunca derruba a aplicação."""
    cfg = current_app.config
    if not mail_configured():
        current_app.logger.warning("E-mail não enviado: SMTP não configurado (MAIL_SERVER).")
        return False

    msg = EmailMessage()
    msg["Subject"] = subject
    msg["From"] = cfg["MAIL_DEFAULT_SENDER"]
    msg["To"] = to
    msg.set_content(text_body)
    if html_body:
        msg.add_alternative(html_body, subtype="html")

    try:
        context = ssl.create_default_context()
        if cfg.get("MAIL_USE_SSL"):
            server = smtplib.SMTP_SSL(cfg["MAIL_SERVER"], cfg["MAIL_PORT"], context=context, timeout=15)
        else:
            server = smtplib.SMTP(cfg["MAIL_SERVER"], cfg["MAIL_PORT"], timeout=15)
            if cfg.get("MAIL_USE_TLS"):
                server.starttls(context=context)
        with server:
            if cfg.get("MAIL_USERNAME"):
                server.login(cfg["MAIL_USERNAME"], cfg["MAIL_PASSWORD"] or "")
            server.send_message(msg)
        return True
    except Exception as exc:  # noqa: BLE001 - registramos apenas o tipo do erro
        current_app.logger.error("Falha ao enviar e-mail (%s).", type(exc).__name__)
        return False
