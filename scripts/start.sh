#!/usr/bin/env bash
# Inicia o GM FINANÇAS em produção.
# O banco (tabelas, índices, migrations e conta do administrador) é preparado
# automaticamente pelo gunicorn.conf.py (on_starting) antes do site abrir.
set -e
cd "$(dirname "$0")/.."
exec gunicorn wsgi:app -c gunicorn.conf.py
