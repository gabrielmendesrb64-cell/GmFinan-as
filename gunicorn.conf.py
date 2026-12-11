"""Configuração do servidor de produção (Gunicorn)."""
import os

bind = f"0.0.0.0:{os.environ.get('PORT', '8000')}"
workers = int(os.environ.get("WEB_CONCURRENCY", "2"))
threads = int(os.environ.get("GUNICORN_THREADS", "2"))
timeout = int(os.environ.get("GUNICORN_TIMEOUT", "60"))
graceful_timeout = 30
keepalive = 5
# Logs vão para a saída padrão (a hospedagem mostra no painel).
accesslog = "-"
errorlog = "-"
loglevel = os.environ.get("LOG_LEVEL", "info").lower()
# Não registra query string (pode conter filtros/nomes) — só método, caminho e status.
access_log_format = '%(h)s "%(m)s %(U)s" %(s)s %(b)s %(L)ss'
forwarded_allow_ips = "*"


def on_starting(server):
    """Roda UMA vez, antes de abrir o site, com qualquer comando que use o gunicorn.

    Prepara o banco automaticamente (migrations, tabelas e índices que faltarem,
    verificação e conta do administrador) sem nunca apagar dados.
    Se falhar, o erro aparece explicado no log e o servidor NÃO sobe — assim o
    site nunca parece estar funcionando com o banco quebrado. A hospedagem
    tenta iniciar de novo automaticamente.
    """
    import sys

    from app.db_setup import run_startup_preparation

    if not run_startup_preparation(server.log):
        sys.exit(1)
