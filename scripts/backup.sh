#!/usr/bin/env bash
# Faz backup completo do banco do GM FINANÇAS.
# Uso:  ./scripts/backup.sh            (lê DATABASE_URL do .env ou do ambiente)
# Gera: backups/gmfinancas-AAAAMMDD-HHMMSS.dump
set -euo pipefail
cd "$(dirname "$0")/.."

if [ -z "${DATABASE_URL:-}" ] && [ -f .env ]; then
  DATABASE_URL=$(grep -E '^DATABASE_URL=' .env | head -1 | cut -d= -f2-)
fi
if [ -z "${DATABASE_URL:-}" ]; then
  echo "ERRO: DATABASE_URL não definida." >&2; exit 1
fi
# pg_dump não entende o sufixo "+psycopg" do SQLAlchemy
URL="${DATABASE_URL/postgresql+psycopg:/postgresql:}"
URL="${URL/postgres:\/\//postgresql://}"

mkdir -p backups
FILE="backups/gmfinancas-$(date +%Y%m%d-%H%M%S).dump"
pg_dump --format=custom --no-owner --no-privileges --dbname="$URL" --file="$FILE"
echo "Backup criado: $FILE ($(du -h "$FILE" | cut -f1))"

# Mantém só os 30 backups mais recentes
ls -1t backups/gmfinancas-*.dump 2>/dev/null | tail -n +31 | xargs -r rm --
