#!/usr/bin/env bash
set -euo pipefail

: "${BACKUP_DIR:?BACKUP_DIR nao configurado}"
RETENTION_DAYS="${BACKUP_RETENTION_DAYS:-35}"
if ! [[ "$RETENTION_DAYS" =~ ^[0-9]+$ ]] || [ "$RETENTION_DAYS" -lt 1 ] || [ "$RETENTION_DAYS" -gt 35 ]; then
  echo "BACKUP_RETENTION_DAYS deve estar entre 1 e 35." >&2
  exit 2
fi

cutoff_minutes=$((RETENTION_DAYS * 1440))
count="$(find "$BACKUP_DIR" -maxdepth 1 -type f -name 'sitos-*.dump.gpg' | wc -l)"
old="$(find "$BACKUP_DIR" -maxdepth 1 -type f -name 'sitos-*.dump.gpg' -mmin +"$cutoff_minutes" | wc -l)"
echo "backups_total=$count backups_acima_de_${RETENTION_DAYS}d=$old"
[ "$old" -eq 0 ]
