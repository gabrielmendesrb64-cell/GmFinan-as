#!/usr/bin/env bash
# Inicia o GM FINANÇAS em produção: aplica as migrations e sobe o servidor.
set -e
cd "$(dirname "$0")/.."
export FLASK_APP="wsgi:app"
echo ">> Aplicando migrations do banco de dados..."
flask db upgrade
echo ">> Validando estrutura do banco..."
flask verify-db-schema
echo ">> Conferindo conta do administrador..."
flask ensure-admin
echo ">> Iniciando servidor..."
exec gunicorn wsgi:app -c gunicorn.conf.py
