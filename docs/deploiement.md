# Déploiement en production (Scaleway)

Une VM **DEV1-S** (Amsterdam, `nl-ams-1`) fait tourner la pile `docker compose` : PostgreSQL, API, worker, front (nginx) et **Caddy** (HTTPS automatique). Les images sont construites par GitHub Actions et poussées dans le **Container Registry** Scaleway ; les secrets sont dans **Secret Manager** ; les e-mails partent par **Transactional Email** ; la base est sauvegardée chaque nuit dans **Object Storage**.

```
GitHub (push main) ─▶ Actions : tests ─▶ images api/web ─▶ Container Registry
                                                  └─▶ SSH : deploy.sh sur la VM
VM : deploy.sh ─▶ Secret Manager (secret JSON) ─▶ .env ─▶ docker compose pull + up
Internet ─▶ Caddy :443 ─┬─ /api/* ─▶ api:8000 ─▶ db (PostgreSQL, volume local)
                        └─ reste  ─▶ web:80 (front statique)
worker ─▶ flux RSS, clôture de l'édition à 17 h ; cron 03:30 ─▶ backup.sh ─▶ Object Storage
```

Coût indicatif : **~11 € HT/mois** (DEV1-S ~6,5 €, IPv4 ~3 €, domaine ~1 €, registry, sauvegardes et Secret Manager quelques centimes, Transactional Email gratuit jusqu'à 300 mails/mois). Hausse annoncée par Scaleway au 1er janvier 2027.

Fichiers : [`deploy/`](../deploy) (`compose.yml`, `Caddyfile`, `deploy.sh`, `backup.sh`, `restore.sh`, `host.env.example`) et [`.github/workflows/images.yml`](../.github/workflows/images.yml).

> Les noms exacts des ensembles de permissions IAM et des écrans de la console peuvent varier : vérifiez-les dans la console au moment de la mise en place.

## 1. Projet et ressources Scaleway

Tout dans la région **Paris (fr-par)** sauf la VM, à **Amsterdam (nl-ams-1)** : un compte récent a un quota de 0 VM dans les zones de Paris (`cp_servers_type_*`, vérifiable via l'API IAM `quota`). Le registry, le secret et le bucket restent à Paris ; les sauvegardes sont ainsi dans un autre datacenter que la VM. Notez l'**ID du projet**.

1. **Container Registry** : créer un namespace **privé**, ex. `citizen-news`. Adresse : `rg.fr-par.scw.cloud/citizen-news`.
2. **Object Storage** : créer un bucket **privé**, ex. `citizen-news-backups`. Ajouter une **règle de cycle de vie** : expiration des objets après 30 jours.
3. **Transactional Email** : souscrire l'offre **Essential** (`scw tem offer-subscriptions update name=essential`), ajouter le domaine d'envoi, publier les enregistrements DNS demandés (SPF, DKIM, MX, DMARC), puis `scw tem domain check` jusqu'au statut `checked`.

## 2. Applications IAM (une clé API par usage)

| Application | Permissions (sur le projet) | Où va la clé |
|---|---|---|
| `citizen-news-ci` | `ContainerRegistryFullAccess` | GitHub, secret `SCW_CI_SECRET_KEY` |
| `citizen-news-vm` | `SecretManagerSecretAccess`, `ContainerRegistryReadOnly`, `ObjectStorageBucketsRead`, `ObjectStorageObjectsRead`, `ObjectStorageObjectsWrite` (pas de suppression : c'est la règle de cycle de vie qui purge) | VM, `/opt/citizen-news/host.env` |
| `citizen-news-smtp` | `TransactionalEmailEmailSmtpCreate` | Secret Manager, `SMTP_PASSWORD` |

Pour chaque application : créer la clé API (projet par défaut = `citizen-news`), noter la clé d'accès et la clé secrète (affichée une seule fois).

## 3. Le secret de production

Secret Manager > créer le secret **`citizen-news-prod`** (type clé/valeur ou opaque), contenu JSON, valeurs **toutes entre guillemets** :

```json
{
  "POSTGRES_PASSWORD": "<openssl rand -hex 32>",
  "ADMIN_PASSWORD": "<openssl rand -base64 30>",
  "SMTP_USER": "<ID du projet Scaleway>",
  "SMTP_PASSWORD": "<clé secrète de citizen-news-smtp>",
  "MAIL_FROM": "Citizen News <no-reply@votre-domaine.fr>"
}
```

- Optionnel, dans le même JSON : le modèle des utilisateurs IA et du classement par thème, puis les deux interrupteurs (indépendants). Avec les Generative APIs de Scaleway (clé d'une application IAM dédiée) :

  ```json
  "AI_MODEL": "openai/mistral-small-3.2-24b-instruct-2506",
  "AI_API_BASE": "https://api.scaleway.ai/v1",
  "OPENAI_API_KEY": "<clé secrète de l'application IAM>",
  "AI_USERS_ENABLED": "true",
  "THEMES_ENABLED": "true"
  ```

  Optionnel aussi : les notifications (« la une est parue », rappel pour composer). Une clé générée une fois (`docker run --rm <image api> python -m app.cli vapid-key`, ou sur la VM `docker compose run --rm api python -m app.cli vapid-key`) :

  ```json
  "VAPID_PRIVATE_KEY": "<la valeur affichée>"
  ```

  Ne plus la changer ensuite : les navigateurs abonnés sont liés à sa clé publique (une nouvelle clé les oblige à se réabonner). Sans elle, le menu ne propose pas les notifications.

  `THEMES_ENABLED` remplit l'onglet « Par thème » (sinon il reste vide). Après l'avoir activé, rattraper les sujets déjà dans le bassin sans attendre : `docker compose exec worker python -m app.cli classify-themes`. Ou un autre fournisseur (`ANTHROPIC_API_KEY`, `MISTRAL_API_KEY`…). Et toute variable de réglage du compose (`EDITION_HOUR`, `INGEST_INTERVAL_MINUTES`…).
- Interdits dans les valeurs : apostrophe `'` et retour à la ligne (`deploy.sh` refuse le secret et garde l'ancien `.env`). `POSTGRES_PASSWORD` : lettres, chiffres, `_`, `-` seulement (il entre tel quel dans l'URL de connexion).
- `MAIL_FROM` absent : `Citizen News <no-reply@DOMAIN>`.
- Notez l'**ID du secret**.

**Changer un secret** : créer une nouvelle version dans la console, puis relancer `deploy.sh` (ou un nouveau déploiement). Exception : `POSTGRES_PASSWORD` n'est lu qu'à la création de la base ; pour le changer ensuite, `ALTER USER citizen PASSWORD '…'` dans la base **puis** nouvelle version du secret.

## 4. La VM

1. Instances > créer : **DEV1-S**, zone `nl-ams-1`, image **Ubuntu 24.04**, IPv4 flexible, **volume racine SSD local 20 Go** (inclus dans le prix ; sinon la CLI crée un volume block de 10 Go facturé à part) :
   `scw instance server create zone=nl-ams-1 type=DEV1-S image=ubuntu_noble name=citizen-news ip=new root-volume=l:20G security-group-id=<id>`
2. Groupe de sécurité (dans la zone de la VM) : entrant refusé par défaut, autoriser TCP 22 (ouvert à tous : la CI se connecte depuis les IP changeantes de GitHub ; authentification par clé seulement), TCP 80, TCP 443, UDP 443. Scaleway y bloque d'office la sortie SMTP 25/465/587 : d'où le port 2587 de Transactional Email.
3. DNS : enregistrement `A` du domaine vers l'IPv4 de la VM (avant le premier déploiement : Caddy demande le certificat au démarrage).
4. Sur la VM, en root :

```bash
apt update && apt install -y docker.io docker-compose-v2 rclone curl python3
# 2 Go de swap : marge mémoire pour la DEV1-S
fallocate -l 2G /swapfile && chmod 600 /swapfile && mkswap /swapfile && swapon /swapfile
echo '/swapfile none swap sw 0 0' >> /etc/fstab
# Utilisateur de déploiement (utilisé par la CI en SSH)
adduser --disabled-password --gecos "" deploy && usermod -aG docker deploy
install -d -o deploy -g deploy -m 750 /opt/citizen-news
install -d -o deploy -g deploy -m 700 /home/deploy/.ssh
```

5. Clé SSH de la CI : sur votre poste, `ssh-keygen -t ed25519 -f citizen-news-deploy -N ""`. Mettre `citizen-news-deploy.pub` dans `/home/deploy/.ssh/authorized_keys` (propriétaire `deploy`, mode 600) ; la clé privée va dans GitHub (étape 5).
6. `/opt/citizen-news/host.env` (propriétaire `deploy`, **mode 600**), d'après [`deploy/host.env.example`](../deploy/host.env.example) : clés de `citizen-news-vm`, ID du secret, registry, domaine, bucket.
7. Sauvegarde nocturne, `crontab -e` en tant que `deploy` :

```
30 3 * * * /opt/citizen-news/backup.sh >> /opt/citizen-news/backup.log 2>&1
```

## 5. GitHub

Settings > Secrets and variables > Actions :

| Type | Nom | Valeur |
|---|---|---|
| Variable | `SCW_REGISTRY` | `rg.fr-par.scw.cloud/citizen-news` |
| Variable | `DEPLOY_HOST` | IPv4 de la VM (ou le domaine) |
| Variable | `DEPLOY_USER` | `deploy` |
| Secret | `SCW_CI_SECRET_KEY` | clé secrète de `citizen-news-ci` |
| Secret | `DEPLOY_SSH_KEY` | contenu de `citizen-news-deploy` (clé privée) |
| Secret | `DEPLOY_KNOWN_HOSTS` | sortie de `ssh-keyscan -t ed25519 <IP>` (empreinte vérifiée sur la console de la VM) |

Le workflow : sur chaque PR, les tests de l'API ; sur `main`, tests puis images `citizen-news-api` et `citizen-news-web` (tags `<sha>` et `latest`) puis déploiement (copie de `deploy/` dans `/opt/citizen-news/` et `deploy.sh <sha>`). Sans `SCW_REGISTRY`, seuls les tests tournent ; sans `DEPLOY_HOST`, pas de déploiement. Lancement manuel : onglet Actions > *Run workflow*.

## 6. Premier déploiement

1. Merger sur `main` (ou *Run workflow*) et suivre le run.
2. Sur la VM : `cd /opt/citizen-news && docker compose ps` (tout `running`, `api` `healthy`).
3. Premier ingest sans attendre 15 min : `docker compose exec worker python -m app.cli refresh`.
4. Ouvrir `https://<domaine>`, se connecter par lien magique (vérifie Transactional Email), puis `/admin`.
5. Tester la sauvegarde **et** la restauration une fois : `./backup.sh`, puis `./restore.sh` (liste) et `./restore.sh latest`.

## Environnement actuel

| Élément | Valeur |
|---|---|
| URL | https://citizen.massivityreport.com (DNS chez Gandi : `A`, SPF, MX, DKIM, DMARC sous `citizen`) |
| VM | `citizen-news`, DEV1-S, `nl-ams-1`, IP 51.15.59.254 |
| Registry | `rg.fr-par.scw.cloud/citizen-news` |
| Secret | `citizen-news-prod` (fr-par) |
| Sauvegardes | bucket `massivity-citizen-news-backups` (fr-par), expiration 30 jours |
| Mail | Transactional Email, domaine `citizen.massivityreport.com`, offre Essential |

## Exploitation

| Quoi | Commande (dans `/opt/citizen-news`) |
|---|---|
| État, journaux | `docker compose ps`, `docker compose logs -f api worker` |
| Redéployer (ex. après un changement de secret) | `./deploy.sh` (tag `latest`) |
| Revenir à une version | `./deploy.sh <sha d'un commit de main>` |
| Classement avant clôture | `docker compose exec worker python -m app.cli close-edition --dry-run` |
| Sauvegardes | `./restore.sh` (liste), `tail backup.log` |
| Restaurer | `./restore.sh latest` ou `./restore.sh <fichier>` (arrête API, worker et Caddy pendant l'opération) |

- **Mises à jour système** : Ubuntu installe les correctifs de sécurité seul (`unattended-upgrades`) ; un redémarrage de la VM relance la pile (`restart: unless-stopped`).
- **PostgreSQL** : version mineure = changer le tag `postgres:16` dans `deploy/compose.yml` ; version majeure (16 → 17) = sauvegarde, nouveau volume, restauration.
- **Limites** : une seule VM, pas de haute disponibilité ; en cas de perte de la VM, jusqu'à 24 h de données perdues (dernière sauvegarde). Passer plus tard à une base managée ne touche pas au code : dans `deploy/compose.yml`, retirer le service `db` et lire `DATABASE_URL` depuis le secret.
- **Journaux** : Caddy n'a pas de journal d'accès et le nginx du front ne journalise que le chemin (`$uri`) : le jeton du lien magique, dans la query string, n'est écrit nulle part.
