#!/usr/bin/env bash
# Sauvegarde de la base (pg_dump, format custom compressé) vers le bucket Object Storage $BACKUP_BUCKET.
# Lancé chaque nuit par cron (voir docs/deploiement.md) ; la durée de conservation est une règle de cycle de vie
# du bucket (30 jours). Restauration : restore.sh.
set -euo pipefail
cd "$(dirname "$0")"

set -a
# shellcheck source=/dev/null
. ./host.env
set +a
for var in SCW_ACCESS_KEY SCW_SECRET_KEY SCW_REGION BACKUP_BUCKET; do
  [ -n "${!var:-}" ] || { echo "host.env : $var manquant" >&2; exit 1; }
done

# Remote rclone « scw » défini par variables d'environnement (aucun fichier de configuration).
export RCLONE_CONFIG_SCW_TYPE=s3 RCLONE_CONFIG_SCW_PROVIDER=Scaleway \
  RCLONE_CONFIG_SCW_ACCESS_KEY_ID="$SCW_ACCESS_KEY" RCLONE_CONFIG_SCW_SECRET_ACCESS_KEY="$SCW_SECRET_KEY" \
  RCLONE_CONFIG_SCW_REGION="$SCW_REGION" RCLONE_CONFIG_SCW_ENDPOINT="s3.$SCW_REGION.scw.cloud" \
  RCLONE_S3_NO_CHECK_BUCKET=true

name="citizen-news-$(date -u +%Y-%m-%dT%H%M%SZ).dump"
# pipefail : un pg_dump en échec fait échouer le script (et cron le signale dans backup.log).
docker compose exec -T db sh -c 'pg_dump -U "$POSTGRES_USER" -d "$POSTGRES_DB" -Fc' \
  | rclone rcat "scw:$BACKUP_BUCKET/$name"
echo "$(date -Is) sauvegarde OK : $name"
