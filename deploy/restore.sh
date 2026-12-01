#!/usr/bin/env bash
# Restaure une sauvegarde de backup.sh. REMPLACE le contenu de la base.
#   /opt/citizen-news/restore.sh            # liste les sauvegardes
#   /opt/citizen-news/restore.sh latest     # restaure la plus récente
#   /opt/citizen-news/restore.sh citizen-news-2026-12-01T033000Z.dump
set -euo pipefail
cd "$(dirname "$0")"

set -a
# shellcheck source=/dev/null
. ./host.env
set +a
export RCLONE_CONFIG_SCW_TYPE=s3 RCLONE_CONFIG_SCW_PROVIDER=Scaleway \
  RCLONE_CONFIG_SCW_ACCESS_KEY_ID="$SCW_ACCESS_KEY" RCLONE_CONFIG_SCW_SECRET_ACCESS_KEY="$SCW_SECRET_KEY" \
  RCLONE_CONFIG_SCW_REGION="$SCW_REGION" RCLONE_CONFIG_SCW_ENDPOINT="s3.$SCW_REGION.scw.cloud" \
  RCLONE_S3_NO_CHECK_BUCKET=true

if [ $# -eq 0 ]; then
  rclone lsl "scw:$BACKUP_BUCKET" | sort -k2,3
  exit 0
fi
name="$1"
if [ "$name" = latest ]; then
  name=$(rclone lsf "scw:$BACKUP_BUCKET" --include 'citizen-news-*.dump' | sort | tail -n 1)
  [ -n "$name" ] || { echo "aucune sauvegarde dans $BACKUP_BUCKET" >&2; exit 1; }
fi

read -r -p "Remplacer la base par $name ? Tapez « oui » : " answer
[ "$answer" = oui ] || { echo "abandon"; exit 1; }

# L'API et le worker sont arrêtés pendant la restauration (pas d'écriture, pas de clôture d'édition).
docker compose stop api worker caddy
rclone cat "scw:$BACKUP_BUCKET/$name" \
  | docker compose exec -T db sh -c 'pg_restore -U "$POSTGRES_USER" -d "$POSTGRES_DB" --clean --if-exists --no-owner'
docker compose up -d
echo "restauré : $name"
