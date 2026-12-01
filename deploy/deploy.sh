#!/usr/bin/env bash
# Déploie (ou redéploie) Citizen News sur la VM. Lancé par la CI après chaque build, ou à la main :
#   /opt/citizen-news/deploy.sh            # tag "latest"
#   /opt/citizen-news/deploy.sh <sha>      # une version précise (retour arrière : le sha d'un commit précédent)
# 1. lit host.env (identifiants de la VM, non versionné) ;
# 2. lit le secret JSON dans Scaleway Secret Manager et écrit .env (chmod 600) ;
# 3. se connecte au Container Registry, tire les images et relance la pile.
set -euo pipefail
cd "$(dirname "$0")"

set -a
# shellcheck source=/dev/null
. ./host.env
set +a
for var in SCW_SECRET_KEY SCW_REGION SCW_SECRET_ID REGISTRY DOMAIN; do
  [ -n "${!var:-}" ] || { echo "host.env : $var manquant" >&2; exit 1; }
done
IMAGE_TAG="${1:-latest}"
[[ "$IMAGE_TAG" =~ ^[A-Za-z0-9._-]+$ ]] || { echo "tag invalide : $IMAGE_TAG" >&2; exit 1; }

# Dernière version activée du secret : {"data": "<base64 du JSON>"}.
secret_response=$(curl -fsS -H "X-Auth-Token: $SCW_SECRET_KEY" \
  "https://api.scaleway.com/secret-manager/v1beta1/regions/$SCW_REGION/secrets/$SCW_SECRET_ID/versions/latest_enabled/access")

# .env : une ligne KEY='valeur' par clé du secret, plus les valeurs de host.env. Entre apostrophes, docker compose
# prend la valeur telle quelle (pas d'interpolation de $…) : d'où le refus des apostrophes et retours à la ligne.
render_env=$(cat <<'PY'
import base64, json, re, sys

domain, registry, image_tag = sys.argv[1:4]
try:
    secret = json.loads(base64.b64decode(json.load(sys.stdin)["data"]))
except (ValueError, KeyError) as exc:
    sys.exit(f"secret : JSON illisible ({exc})")
if not isinstance(secret, dict):
    sys.exit("secret : il doit contenir un objet JSON {\"CLE\": \"valeur\", ...}")
secret.setdefault("MAIL_FROM", f"Citizen News <no-reply@{domain}>")
secret.update(DOMAIN=domain, REGISTRY=registry, IMAGE_TAG=image_tag)
for key, value in secret.items():
    if not re.fullmatch(r"[A-Z_][A-Z0-9_]*", key):
        sys.exit(f"secret : clé invalide : {key}")
    if not isinstance(value, str):
        sys.exit(f"secret : valeur non textuelle (mettez-la entre guillemets) : {key}")
    if re.search(r"['\n\r]", value):
        sys.exit(f"secret : apostrophe ou retour à la ligne interdit dans : {key}")
for key in ("ADMIN_PASSWORD", "SMTP_USER", "SMTP_PASSWORD"):
    if not secret.get(key):
        sys.exit(f"secret : {key} manquant")
# POSTGRES_PASSWORD entre dans DATABASE_URL sans encodage : caractères sûrs seulement (openssl rand -hex 32).
if not re.fullmatch(r"[A-Za-z0-9_-]{16,}", secret.get("POSTGRES_PASSWORD", "")):
    sys.exit("secret : POSTGRES_PASSWORD absent ou invalide (16+ caractères [A-Za-z0-9_-])")
for key, value in secret.items():
    print(f"{key}='{value}'")
PY
)
umask 077
python3 -c "$render_env" "$DOMAIN" "$REGISTRY" "$IMAGE_TAG" <<<"$secret_response" > .env.tmp \
  || { rm -f .env.tmp; exit 1; }
mv .env.tmp .env

echo "$SCW_SECRET_KEY" | docker login "rg.$SCW_REGION.scw.cloud" -u nologin --password-stdin >/dev/null
docker compose pull --quiet
docker compose up -d --remove-orphans
docker image prune -f >/dev/null
docker compose ps
