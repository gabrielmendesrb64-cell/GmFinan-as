#!/usr/bin/env bash
# Inicia o GM FINANÇAS em produção: aplica as migrations e sobe o servidor.
set -e
cd "$(dirname "$0")/.."
echo ">> Aplicando migrations do banco de dados..."
flask db upgrade
echo ">> Conferindo conta do administrador..."
flask ensure-admin
echo ">> Iniciando servidor..."
exec gunicorn wsgi:app -c gunicorn.conf.py
