#!/usr/bin/env bash
set -euo pipefail

: "${DATABASE_URL:?DATABASE_URL nao configurado}"
: "${BACKUP_DIR:?BACKUP_DIR nao configurado}"
: "${BACKUP_PASSPHRASE_FILE:?BACKUP_PASSPHRASE_FILE nao configurado}"

RETENTION_DAYS="${BACKUP_RETENTION_DAYS:-35}"
if ! [[ "$RETENTION_DAYS" =~ ^[0-9]+$ ]] || [ "$RETENTION_DAYS" -lt 1 ] || [ "$RETENTION_DAYS" -gt 35 ]; then
  echo "BACKUP_RETENTION_DAYS deve estar entre 1 e 35 (teto de 35 dias)." >&2
  exit 2
fi
if [ ! -r "$BACKUP_PASSPHRASE_FILE" ]; then
  echo "Arquivo de senha de backup ilegivel: $BACKUP_PASSPHRASE_FILE" >&2
  exit 2
fi
mkdir -p "$BACKUP_DIR"
chmod 700 "$BACKUP_DIR"

prune() {
  local cutoff_minutes=$((RETENTION_DAYS * 1440))
  local removed=0
  while IFS= read -r -d '' old; do
    rm -- "$old"
    removed=$((removed + 1))
  done < <(find "$BACKUP_DIR" -maxdepth 1 -type f -name 'sitos-*.dump.gpg' -mmin +"$cutoff_minutes" -print0)
  find "$BACKUP_DIR" -maxdepth 1 -type f -name 'sitos-*.dump.gpg.tmp' -mmin +60 -delete
  echo "backups_removidos=$removed retencao_dias=$RETENTION_DAYS"
}

if [ "${1:-}" = "--prune-only" ]; then
  prune
  exit 0
fi

stamp="$(date -u +%Y%m%dT%H%M%SZ)"
target="$BACKUP_DIR/sitos-$stamp.dump.gpg"
tmp="$target.tmp"
umask 077
cleanup() { rm -f -- "$tmp"; }
trap cleanup EXIT

pg_dump --format=custom --no-owner --no-privileges "$DATABASE_URL" \
  | gpg --batch --yes --pinentry-mode loopback --passphrase-file "$BACKUP_PASSPHRASE_FILE" \
      --symmetric --cipher-algo AES256 --output "$tmp"
mv -- "$tmp" "$target"
trap - EXIT
chmod 600 "$target"
echo "backup_criado=$(basename "$target") bytes=$(wc -c < "$target")"
prune
