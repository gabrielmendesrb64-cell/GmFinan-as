#!/usr/bin/env bash
# Restaura um backup do GM FINANÇAS. ATENÇÃO: substitui os dados atuais do banco de destino.
# Uso:  ./scripts/restore.sh backups/gmfinancas-20261210-120000.dump
set -euo pipefail
cd "$(dirname "$0")/.."

FILE="${1:-}"
if [ -z "$FILE" ] || [ ! -f "$FILE" ]; then
  echo "Uso: ./scripts/restore.sh caminho/do/backup.dump" >&2; exit 1
fi
if [ -z "${DATABASE_URL:-}" ] && [ -f .env ]; then
  DATABASE_URL=$(grep -E '^DATABASE_URL=' .env | head -1 | cut -d= -f2-)
fi
URL="${DATABASE_URL/postgresql+psycopg:/postgresql:}"
URL="${URL/postgres:\/\//postgresql://}"

echo "Isto vai SUBSTITUIR os dados do banco configurado em DATABASE_URL pelo backup $FILE."
read -r -p "Digite RESTAURAR para confirmar: " ok
[ "$ok" = "RESTAURAR" ] || { echo "Cancelado."; exit 1; }

pg_restore --clean --if-exists --no-owner --no-privileges --dbname="$URL" "$FILE"
echo "Restauração concluída."
