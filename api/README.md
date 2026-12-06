# API Citizen News

Backend FastAPI + PostgreSQL. Contrat HTTP : [`docs/api-contract.md`](../docs/api-contract.md). Lancement et variables d'environnement : [README racine](../README.md). Tests : [section Tests](#tests).

## Alimentation en sujets

```
flux RSS ──ingest──▶ articles ──cluster──▶ topics
```

V2 : chaque citoyen compose sa une de 10 sujets (table `selections`), figée en une une collective à 17 h (`editions`, `edition_topics`). Le schéma vient de la migration 0009, **irréversible côté données** : les votes et le halving V1 ont été supprimés (sauvegarde avant migration : voir le [README racine](../README.md#mise-à-niveau-depuis-la-v1--suppression-irréversible-des-données-de-vote)). Le bassin, la une personnelle, le brouillon du lien magique, l'agrégation, la clôture à 17 h (worker), les éditions publiées, l'aperçu et les listes admin sont en place (contrat : [`docs/api-contract.md`](../docs/api-contract.md)).

```
```

### Commandes

Dans le conteneur (le service `worker` du compose les lance en boucle) :

```bash
docker compose run --rm api python -m app.cli ingest    # récupère les flux de config/feeds.yaml
docker compose run --rm api python -m app.cli cluster   # regroupe les articles en sujets
docker compose run --rm api python -m app.cli refresh   # ingest puis cluster
docker compose run --rm api python -m app.cli close-edition            # publie l'édition due visée (target_edition, idempotent)
docker compose run --rm api python -m app.cli close-edition --dry-run  # affiche le classement, ne publie rien
docker compose run --rm api python -m app.cli close-edition --dry-run --now 2026-11-27T16:05:00Z   # idem, à une horloge simulée (fuseau obligatoire)
docker compose run --rm -e DEMO_SEED=true api python -m app.cli close-edition --now 2026-11-27T16:05:00Z   # publie VRAIMENT à cette heure : développement seulement
docker compose run --rm api python -m app.cli run --interval-minutes 15   # refresh en boucle + clôture chaque minute
docker compose exec worker python -m app.cli classify-themes [--limit 40] # classe par thème les sujets du bassin non classés
```

Le service `worker` exécute `run`. Deux boucles dans le même processus : l'ingestion toutes les `INGEST_INTERVAL_MINUTES` (15) et, dans un second thread, le tick de clôture toutes les 60 s (le premier tick est immédiat : un worker arrêté rattrape au démarrage). Chaque tick journalise ses exceptions sans s'arrêter ; SIGINT/SIGTERM arrêtent proprement les deux. Intervalle : variable `INGEST_INTERVAL_MINUTES` (défaut 15). Un flux en erreur (réseau, 404, XML invalide) est consigné dans les logs et n'arrête pas les autres ; `ingest` ne retourne un code d'erreur que si **aucun** flux n'a pu être lu. `--now` (horloge simulée) est utilisable avec `--dry-run` partout ; sans `--dry-run` il est refusé (code 2) sauf avec `DEMO_SEED=true` et `COOKIE_SECURE=false`, pour qu'on ne publie jamais une édition à une date fictive en production. Toutes les commandes sont idempotentes : les relancer ne duplique rien. Le worker doit recevoir les mêmes `EDITION_HOUR`, `EDITION_TIMEZONE` et `POOL_START_HOUR` que l'API (le compose les passe aux deux) : le bassin au moment de la clôture est celui que les citoyens ont vu.

### `config/feeds.yaml`

Une entrée par média : `name` et `feed_url`. Chargement validé (`config/feeds.py`) : URL `http(s)` valide, doublons de nom ou d'URL refusés, champs inconnus refusés. **Ce fichier ne sert qu'à initialiser la base.** La base (`media_sources`) est la référence, gérée depuis /admin (onglet Sources) : à chaque `ingest`, `sync_sources` n'ajoute que les flux du YAML qui manquent (clé : `feed_url`). Elle ne renomme jamais une source existante, ne réactive jamais une source désactivée et ne recrée jamais une source supprimée définitivement (table `deleted_sources`). Modifier un nom dans le YAML n'a donc aucun effet sur une source déjà en base ; retirer un flux du YAML ne le retire pas de la base.

La liste de départ compte 12 médias ; les URL ont été vérifiées le 26/11/2026. Les Echos (403/503 pour un client automatique) n'est pas inclus. Les articles sont dédupliqués par URL ; le résumé est nettoyé du HTML.

### `config/clustering.yaml`

| Paramètre | Défaut | Effet |
|---|---|---|
| `similarity_threshold` | 0.35 | Similarité cosinus minimale (entre 0 et 1, exclus) pour rattacher un article à un sujet existant. |
| `window_hours` | 48 | Fenêtre de temps : seuls les articles publiés dans la fenêtre sont regroupés, et un sujet sans nouvel article depuis plus longtemps n'accepte plus de rattachement. Le bassin part de la veille à `POOL_START_HOUR` (au plus 29 h avant la clôture avec 12 h), indépendant de ce paramètre. |
| `min_sources_for_front` | 2 | Nombre de **médias distincts** minimal pour qu'un sujet soit dans le bassin, comptés parmi les articles datés depuis le début du bassin (la veille à `POOL_START_HOUR`). Plusieurs articles d'un même média comptent pour une seule source. |

#### Comment ça marche

Chaque article devient un vecteur TF-IDF : le titre compte 3 fois (il est répété avant le résumé), les accents et la casse sont normalisés (« Élysée » = « elysee »), les mots vides français sont ignorés. Les articles non rattachés sont traités du plus ancien au plus récent : chacun rejoint le sujet dont le centroïde est le plus proche si la similarité atteint le seuil, sinon il crée un sujet. Un article déjà rattaché n'est jamais déplacé, d'où l'idempotence.

Le titre du sujet est celui de l'article le plus représentatif (le plus proche du centroïde ; à 0,01 près, le plus court) et le résumé est celui du même article, tronqué à ~280 caractères. `first_seen_at` et `updated_at` sont la date du plus ancien et du plus récent article du sujet.

#### Choisir le seuil

- Trop **bas** : des sujets distincts fusionnent (le même ministre dans deux affaires différentes).
- Trop **haut** : un même événement reste éclaté en plusieurs sujets à une seule source, donc invisible.
- Méthode : lancer `refresh` sur une base vide, parcourir les sujets (`GET /api/admin/topics`, ou le bassin `GET /api/topics/pool?tab=recent`) et repérer, d'une part, les sujets qui mélangent des articles sans rapport (monter le seuil), d'autre part les doublons évidents entre sujets (baisser le seuil). Sur les vrais flux (~350 articles), 0,35 regroupe correctement les articles d'un même événement (10 médias sur une même affaire judiciaire) sans fusion abusive observée.
- Le TF-IDF est réajusté à chaque exécution sur les articles de la fenêtre (les poids IDF varient donc d'un run à l'autre) ; le résultat reste déterministe pour un état de base et une date donnés. Un article déjà rattaché n'est jamais réévalué : **changer le seuil ne recalcule pas l'existant** et ne vaut que pour les nouveaux articles.
- Après changement, repartir d'une base vide (`docker compose down -v`) : les rattachements existants ne sont pas recalculés.

### Endpoints

`/api/topics/front`, `/api/vote/next`, `/api/votes*` et `/api/halving/config` (V1) sont supprimés. Les sujets se consultent dans le bassin (`GET /api/topics/pool`) et dans le backoffice (`/api/admin/topics`).

- **Bassin** (`app/services/pool.py`) : `eligible_pool(session, now, topic_ids=None, *, edition_date)` est LA règle d'éligibilité : au moins `min_sources_for_front` médias distincts parmi les articles datés — `published_at`, sinon `fetched_at` — entre la veille de `edition_date` à `POOL_START_HOUR` (heure locale) et `now` + 1 h, sans dépasser la clôture de cette édition (un worker en retard ne compte rien de daté après). Début fixe : un sujet n'en sort pas pendant la journée. `edition_date` : l'édition en cours de composition (bassin, écritures de la une, utilisateurs IA, thèmes via `composing_edition`), l'édition close pour la clôture et l'aperçu. `pool_history(session, [(edition_date, instant)])` rejoue la même règle à des instants passés, avec les seuls articles déjà récupérés (suivi admin) : une requête SQL agrégée, réutilisée par les écritures de la une et par la clôture (via `aggregate`). La fenêtre de regroupement (`window_hours`, 48 h) n'est pas touchée. La route (`app/routers/topics.py`) fait un nombre constant de requêtes quel que soit le nombre de sujets. `total` = nombre de sujets de l'onglet, `items` plafonné à 300. Réponse `Cache-Control: no-store`.
- **Calendrier** (`app/services/edition_calendar.py`) : `edition_state(session, now)` → `edition_date`, `closes_at` (UTC), `open`. Clôture à `EDITION_HOUR` h `EDITION_TIMEZONE` (zoneinfo, heure d'été gérée). Dès l'heure de clôture l'édition est fermée même sans publication ; elle rouvre pour le lendemain (une vide) quand une ligne `editions` existe pour le jour local. L'horloge est la dépendance `app.deps.clock` (surchargeable dans les tests avec `app.dependency_overrides`).
- **Une personnelle** (`app/services/une.py`, routes `/api/me/une*`) : chaque écriture est une transaction qui verrouille d'abord la ligne du compte (`SELECT … FOR UPDATE`) : deux écritures du même compte sont sérialisées, la limite de 10 ne peut pas être dépassée par des requêtes simultanées. `PUT /api/me/une` (remplacement) exige des sujets existants, pas dans le bassin ; l'ajout unitaire exige le bassin (`422`), `merge` ignore les sujets inconnus ou hors bassin (compte dans `ignored`, tout comme ceux qui ne tiennent plus dans les 10 places ; un sujet déjà dans la une n'est ni ajouté ni ignoré).
- **Agrégation et clôture** (`app/services/aggregation.py`, `edition_close.py`) : `aggregate` classe (score, `source_count`, `updated_at`, `id`), repère les égalités et capte les données de publication sans rien écrire ; `close_due_edition(session, now)` (worker, `close-edition`) publie `target_edition` (la plus ancienne édition due qui a des unes, sinon la plus récente : un jour avec des unes n'est jamais sauté ; même règle pour l'aperçu admin) : verrou advisory, une transaction, idempotente (voir le contrat). L'horloge est toujours injectée (`now`). `close-edition --dry-run` affiche le classement de l'édition due, ou de l'édition en cours si rien n'est dû.
- **Éditions publiées** (`app/routers/editions.py`, `app/services/editions.py`) : lecture de la capture figée (jamais recalculée), `GET /api/edition/current` (`no-store`), `GET /api/editions/{date}` et `GET /api/editions` (`public, max-age=30`).
- **Brouillon du lien magique** : `login_tokens.draft` (`{"topic_ids": [...]}`), jamais dans l'URL ni les logs. `POST /api/auth/verify` consomme le jeton (le brouillon est effacé avec lui ; un jeton expiré perd son brouillon à la purge suivante) puis fusionne comme `/me/une/merge` si l'édition est ouverte. Une panne de fusion ne bloque pas la connexion (`draft: null`).

### Données de démonstration

```bash
docker compose run --rm -e DEMO_SEED=true api python -m app.cli seed-demo [--seed 1] [--reset]
```

`app/services/demo.py`. Crée 5 médias fictifs **inactifs** (`https://demo.invalid/N.xml` : le worker ne les interroge pas), 20 sujets « [Démo] … » avec des articles des dernières 24 h, resserrés au besoin pour tenir dans le bassin de l'édition en cours (2 à 5 médias ; un thème chacun sauf un, pour l'onglet « Par thème » sans modèle ; certains avec une `image_url` https fictive), 12 comptes `demo-NN@example.invalid` (aucun e-mail n'est jamais envoyé) avec leurs unes pour l'édition en cours (`edition_state`) : 15 sujets approuvés, des égalités départagées par le nombre de médias puis par la fraîcheur, une égalité à 4 sujets à cheval sur la coupure 10/11, 5 sujets sans approbation ; et 3 éditions passées publiées (copies figées insérées directement : le bassin d'hier n'est pas rejouable) pour l'historique et les permaliens. Relancer **remplace** les données de démo (médias, sujets, comptes `@example.invalid` et `@demo.invalid` du seed V1, éditions dont les sujets sont préfixés « [Démo] ») sans toucher au reste ; `--reset` supprime en plus toutes les éditions et toutes les unes. Même `--seed`, même horloge, mêmes données. Refusé sans `DEMO_SEED=true` et avec `COOKIE_SECURE=true`. Ne jamais l'exécuter en production.

## Utilisateurs IA

Seize comptes IA, un par cluster de la typologie de [Cluster17](https://cluster17.com/les-clusters/) (portraits paraphrasés dans `config/ai_personas.yaml`, à relire avant d'en changer ; la clé `key` d'un persona ne doit jamais changer : c'est l'identifiant du compte). Ils servent d'a priori à la une collective tant que les citoyens sont peu nombreux : un participant chacun, poids négligeable quand les citoyens sont nombreux. Page publique : `/ia` (`GET /api/ia`) ; méthode expliquée dans « Comment ça marche ».

- **Activation** (worker) : `AI_USERS_ENABLED=true`, `AI_MODEL` (n'importe quel modèle [LiteLLM](https://docs.litellm.ai/docs/providers) : `anthropic/claude-haiku-5-5` par défaut, `openai/…`, `mistral/…`, `ollama/…`), la clé du fournisseur dans sa variable habituelle (`ANTHROPIC_API_KEY`, `OPENAI_API_KEY`, `MISTRAL_API_KEY` : le compose les passe au worker ; ajoutez-en une autre au besoin), `AI_API_BASE` optionnel (modèle auto-hébergé, proxy).
- **Quand** : un fil du worker vérifie toutes les 5 minutes ; à partir de `AI_UNE_LEAD_MINUTES` (60) minutes avant la clôture, chaque persona sans une pour l'édition en cours en compose une (un appel au modèle par persona, aucune transaction ouverte pendant l'appel). Un échec (panne, réponse illisible) est journalisé et réessayé au tick suivant, jusqu'à la clôture ; une une déjà enregistrée n'est jamais refaite.
- **À la main** : `docker compose exec worker python -m app.cli ai-unes` (`--force` : sans attendre l'heure ; l'édition doit être ouverte).
- **Réponse du modèle** : JSON `{"choix": [{"id", "raison"}]}` ; seuls les identifiants du bassin sont retenus, sans doublon, 10 au plus ; raison tronquée à 200 caractères. Écriture par `une.replace` (mêmes verrous et règles de clôture qu'un citoyen).
- **Sécurité** : adresse `cluster-NN@ia.citizen-news.invalid` (domaine réservé, aucun mail possible) et `/api/auth/verify` refuse ce domaine : personne ne se connecte en leur nom.
- **Coût** : 16 appels par jour, chacun avec la liste du bassin (≤ 300 sujets, titre + 240 caractères de résumé).
- **Exemple Scaleway Generative APIs** (compatible OpenAI, hébergé à Paris) : `AI_MODEL=openai/mistral-small-3.2-24b-instruct-2506`, `AI_API_BASE=https://api.scaleway.ai/v1`, `OPENAI_API_KEY=<clé IAM>`.

## Thèmes des sujets

Onglet « Par thème » de la composition. Chaque sujet du bassin reçoit **un** thème parmi ceux de `config/themes.yaml` (8 : `politique`, `international`, `economie`, `societe` — faits divers compris —, `environnement`, `sciences`, `culture`, `sport` ; la `key` est stockée en base et utilisée par l'API : ne jamais la renommer ; `label` est affiché ; `hint` aide le modèle). Code : `app/services/themes.py`.

- **Activation** (worker) : `THEMES_ENABLED=true`. Même modèle que les utilisateurs IA : `AI_MODEL`, `AI_API_BASE`, clé du fournisseur, `AI_TIMEOUT_SECONDS` (les deux interrupteurs sont indépendants). Désactivé : rien n'est classé, l'onglet affiche un message d'attente.
- **Quand** : un fil du worker (`themes-tick`) toutes les 5 minutes, à part de l'ingestion et de la clôture. Il prend les sujets **du bassin** non classés, les plus récents d'abord, 40 au plus par passage ; un sujet tout juste regroupé est classé au passage suivant. Un sujet est classé une fois : il garde son thème quand il gagne des articles.
- **Appel** : un appel par sujet, température 0, aucune transaction ouverte pendant l'appel. Le modèle reçoit la liste des thèmes (clé et indication), le titre du sujet et jusqu'à 8 titres d'articles distincts ; il doit répondre `{"theme": "<clé>"}` (la clé seule est aussi acceptée). Toute autre réponse laisse le sujet non classé (`NULL`). Un thème posé entre-temps n'est jamais écrasé.
- **Échecs** : réponse invalide ou erreur du fournisseur = un essai compté (`theme_attempts`) ; nouvel essai après 30 minutes, 5 essais au plus, puis le sujet reste non classé. Après 3 erreurs du fournisseur de suite (panne, clé absente), le passage s'arrête sans compter d'essai aux sujets restants.
- **À la main** : `docker compose exec worker python -m app.cli classify-themes [--limit N]` ignore le délai et la limite d'essais (rattrapage, ou après avoir corrigé la configuration). Code 1 si un sujet n'a pas pu être classé.
- **API** : `GET /api/topics/pool?tab=theme[&theme=<clé>]` ; chaque carte porte `theme`, la réponse donne `themes` (thèmes non vides du bassin avec leur nombre). Voir `docs/api-contract.md`.
- **Coût** : quelques dizaines d'appels courts par jour (un par nouveau sujet du bassin, environ 300 tokens chacun) : de l'ordre de quelques centimes par mois avec un petit modèle.
- **Changer la liste** : ajouter un thème est sans risque (les sujets déjà classés gardent le leur). Retirer une clé : les sujets qui l'avaient apparaissent comme non classés (`theme: null`) sans être reclassés automatiquement ; remettre leur colonne `theme` à `NULL` en base pour qu'ils le soient.

## Comptes et sessions

Flux (détail des routes dans le [contrat](../docs/api-contract.md)) :

```
POST /api/auth/magic-link ─▶ login_tokens (hash) ─▶ e-mail {APP_BASE_URL}/connexion?token=…
POST /api/auth/verify     ─▶ jeton consommé, compte créé au 1er usage ─▶ sessions (hash) + cookie cn_session
GET /api/me · POST /api/auth/logout   (cookie requis)
```

- **Jetons** : `secrets.token_urlsafe(32)`, stockés uniquement hachés (SHA-256) : lien magique dans `login_tokens` (expire après `LOGIN_TOKEN_TTL_MINUTES`, usage unique consommé par un `UPDATE … WHERE used_at IS NULL` atomique), session dans `sessions` (`SESSION_TTL_DAYS`). Pas de JWT : la déconnexion révoque la session côté serveur. Jetons expirés ou utilisés et sessions expirées sont purgés à chaque demande de lien et à chaque vérification (au bout d'un jour pour les jetons).
- **Cookie** `cn_session` : `httpOnly`, `SameSite=Lax`, `Secure` si `COOKIE_SECURE=true`, `Max-Age` = durée de session.
- **Pas d'énumération** : `magic-link` répond `202 {}` dans tous les cas (l'e-mail est envoyé aussi pour une adresse inconnue : le compte n'est créé qu'à la vérification) ; l'échec d'envoi n'est pas visible de l'appelant. `verify` répond `400` au message unique « Lien de connexion invalide ou expiré » (inconnu, expiré ou déjà utilisé).
- **Données personnelles** : `accounts` ne contient que l'e-mail et la date de création. Aucune IP en base ; le limiteur de débit les garde en mémoire, le temps de la fenêtre. L'e-mail dans `login_tokens` est supprimé un jour après expiration ou usage.
- **Protéger une route** : `account: Account = Depends(current_account)` (`app/deps.py`) ; `401 {"detail": "Authentification requise"}` sans session valide.

### Backoffice (`/api/admin`)

- Mot de passe unique `ADMIN_PASSWORD` (comparaison en temps constant ; `SecretStr`, jamais journalisé). Refus de démarrer avec le défaut de développement si `COOKIE_SECURE=true`, avertissement au démarrage sinon.
- `POST /api/admin/login` → cookie `cn_admin` (`httpOnly`, `SameSite=Lax`, `Secure` selon `COOKIE_SECURE`, `Path=/api/admin`, 8 h) ; session hachée dans `admin_sessions`, purgée à l'expiration lors d'un login. Limite par IP : `RATE_LIMIT_ADMIN_LOGIN_PER_IP` / `RATE_LIMIT_ADMIN_LOGIN_WINDOW_SECONDS`.
- **Sources** (`app/services/sources.py`, routes `/api/admin/sources`, contrat dans `docs/api-contract.md`) : `media_sources.active` ; l'ingestion ne lit que les sources actives. Désactiver garde les articles et les sujets (historique conservé : le regroupement et le bassin ne filtrent pas sur `active`). Supprimer est définitif et exige `?confirm=<nombre d'articles>` ; les articles partent en cascade, l'URL est inscrite dans `deleted_sources`. Un sujet qui perd tous ses articles reste en base (ses sélections aussi) mais n'est plus éligible nulle part.
- **Articles et sujets** (`app/services/admin_articles.py`, `admin_topics.py`, contrat dans `docs/api-contract.md`) : lecture seule, pagination et tri côté serveur (`ORDER BY` pris dans une table fermée, jamais dans l'entrée ; `id` en départage), pas de N+1 (jointures, agrégats en sous-requêtes ; des tests comptent les requêtes). Plus rien de V1 (vote, halving, état des sujets) : `approvals` = comptes ayant le sujet dans leur une de l'édition en cours (`edition_state`, horloge `app.deps.clock`), calculé par un agrégat SQL ; le détail ajoute l'historique (30 dernières éditions publiées où le sujet figure ou avait des approbations sans être retenu, en SQL). Jamais d'adresse e-mail dans une réponse admin, sauf les routes `/api/admin/feedback` (`app/services/admin_feedback.py` : liste, détail, lu / non lu, réponse par e-mail avec le `Mailer` des liens magiques — envoi d'abord, enregistrement seulement s'il réussit —, suppression des avis ; table `feedback_replies`, migration 0012, suppression en cascade). Migration 0007 : index `articles.source_id` (filtre par source, cascade à la suppression d'une source) ; `published_at` et `topic_id` (articles) étaient déjà indexés.
- **Statistiques** (`app/services/admin_stats.py`, `GET /api/admin/stats`, contrat dans `docs/api-contract.md`) : accueil du backoffice. 24 h glissantes et total (articles par date d'ingestion `fetched_at` ; `selections` = lignes de sélection, par `selections.created_at`), bassin actuel, série de 30 jours UTC (jours vides à 0 ; `pool` = taille du bassin rejoué à la clôture de chaque date). **Bassin** (`app/services/admin_pool.py`, `GET /api/admin/pool`) : bassins rejoués aux 14 dernières clôtures, renouvellement, âges, plus anciens sujets. Requêtes agrégées en nombre constant (un test le vérifie) ; les helpers de jours UTC viennent d'`admin_topics`. Migration 0008 : index `articles.fetched_at` pour les fenêtres de 24 h et de 30 jours sans parcourir toute la table (les totaux restent un comptage complet). Elle créait aussi `votes.created_at`, supprimé avec la table `votes` par la migration 0009.
- **Garde SSRF** (`app/services/safe_fetch.py`) : l'URL d'une nouvelle source est récupérée par le serveur ; hôte public seulement (logique partagée avec `images.py`), toutes les adresses résolues vérifiées, connexion à l'IP validée (DNS rebinding), redirections suivies à la main (5) et revérifiées, 10 s, 5 Mo, proxys d'environnement ignorés, un seul message d'erreur générique. L'ingestion périodique passe par la même garde (`ingest()` appelle `fetch_public` pour chaque flux, ceux de `feeds.yaml` compris) : une source qui redirige plus tard vers une adresse interne, ou dont le DNS change, est refusée et son erreur reste isolée. **Limite** : `getaddrinfo` n'a pas de délai propre, le délai de 10 s n'est vérifié qu'entre les étapes : un serveur DNS qui ne répond pas peut retenir une requête plus longtemps. URL de flux normalisées (schéma et hôte en minuscules, sans fragment) partout où elles sont stockées ou comparées (formulaire, `feeds.yaml`, `deleted_sources`) ; `sync_sources` et la suppression se sérialisent par un verrou consultatif PostgreSQL et l'insertion de départ est un seul `INSERT … WHERE NOT EXISTS (deleted_sources)`.
- **Éditions** (`app/services/admin_editions.py`, contrat dans `docs/api-contract.md`) : `GET /api/admin/edition/preview` appelle exactement `aggregate(...)` (la fonction de `close_due_edition`) pour l'édition ciblée par `edition_state` à l'instant `clock` ; elle ne lit que (aucun verrou, aucune écriture, rien de figé : la clôture suivante publie normalement) ; `GET /api/admin/editions` (paginée `page`/`page_size`) et `GET /api/admin/editions/{date}` (même forme que l'édition publique, `404 Édition introuvable.`).
- **Ajouter une route admin** : l'écrire sur `admin.protected` (`app/routers/admin.py`) : `require_admin` (`app/deps.py`) s'applique à tout le routeur, rien à déclarer par route. Les réponses `/api/admin/*` portent `Cache-Control: no-store` et `X-Robots-Tag: noindex` (middleware de `main.py`).

### E-mail

`app/services/mailer.py` : interface `Mailer.send(to, subject, body)`, deux implémentations choisies par `MAIL_BACKEND`. `smtp` : `smtplib`, `SMTP_HOST` obligatoire (l'application refuse de démarrer sans), STARTTLS par défaut, authentification si `SMTP_USER` est défini. `console` : écrit le message (lien compris) dans le logger `app.mail` : développement seulement. L'envoi se fait après la réponse (`BackgroundTasks`) ; un échec est journalisé sans adresse ni lien.

### Limitation de débit

`app/services/ratelimit.py` : fenêtre glissante en mémoire (interface `RateLimiter`, horloge injectable), **par processus API** (plusieurs processus multiplient la limite ; brancher un stockage partagé derrière l'interface si besoin). Au-delà : `429 {"detail": …}` et en-tête `Retry-After` (secondes).

| Route | Clé | Variable (défaut) |
|---|---|---|
| `POST /api/auth/magic-link` | IP | `RATE_LIMIT_MAGIC_LINK_PER_IP` (20) |
| `POST /api/auth/magic-link` | e-mail normalisé (haché en mémoire) | `RATE_LIMIT_MAGIC_LINK_PER_EMAIL` (5) |
| `POST /api/auth/verify` | IP | `RATE_LIMIT_VERIFY_PER_IP` (30) |
| `POST /api/feedback` | IP | `RATE_LIMIT_FEEDBACK_PER_IP` (10) |
| `POST /api/feedback` | e-mail (celui de la session si connecté) | `RATE_LIMIT_FEEDBACK_PER_EMAIL` (5) |

Fenêtre : `RATE_LIMIT_WINDOW_SECONDS` (3600). Les écritures de la une (`PUT`/`DELETE`/`merge` sur `/api/me/une*`) ont leur limite par compte : `RATE_LIMIT_UNE_WRITES_PER_ACCOUNT` (60) par `RATE_LIMIT_UNE_WINDOW_SECONDS` (60) ; la lecture n'est pas limitée. Réglages d'édition : `EDITION_HOUR` (17), `EDITION_TIMEZONE` (Europe/Paris), `POOL_START_HOUR` (12). Ces variables sont transmises à l'API par le compose.

**Limites connues** : la limite par e-mail est aussi un verrou. Quelqu'un qui connaît l'adresse d'une victime peut épuiser ses 5 demandes et l'empêcher de recevoir un lien pendant une heure (compromis assumé : sans cela, l'API servirait à inonder une boîte de courriels). Derrière un reverse proxy **sans** `TRUST_PROXY=true`, tous les clients partagent l'IP du proxy et donc la limite par IP (20/h) : un seul abus bloque tout le monde ; avec `TRUST_PROXY=true`, la limite redevient individuelle. L'IP est celle de la connexion ; avec `TRUST_PROXY=true`, c'est la **dernière** entrée de `X-Forwarded-For` (celle qu'ajoute le proxy de confiance : les entrées précédentes sont falsifiables). N'activez `TRUST_PROXY` que derrière un proxy qui écrase ou complète cet en-tête, sinon n'importe qui contourne la limite.

Toute erreur de validation (`422`) renvoie `{"detail": "Requête invalide (champ : …)"}` comme le contrat le demande.

### Code

```
app/cli.py                  ingest / cluster / refresh / close-edition / run / seed-demo / ai-unes
app/services/ingest.py      récupération (httpx), parsing (feedparser), upsert
app/services/clustering.py  TF-IDF + similarité cosinus
app/services/topics.py      éligibilité des sujets, construction des TopicCard
app/services/demo.py        données fictives V2 (seed-demo)
app/services/aggregation.py classement, égalités, coupure (clôture et aperçu admin)
app/services/edition_close.py clôture : publication figée, idempotente
app/routers/auth.py         /api/auth/*, /api/me
app/services/auth.py        jetons, comptes, sessions
app/services/mailer.py      Mailer (SMTP, console)
app/services/ratelimit.py   limitation de débit
app/deps.py                 current_account, IP cliente
config/feeds.py, clustering.py   chargeurs validés
tests/fixtures/             flux RSS d'exemple (aucun accès réseau dans les tests)
```

## Tests

```bash
scripts/test-api.sh                         # depuis la racine du dépôt : build si besoin, Postgres léger, pytest, arrêt de Postgres
scripts/test-api.sh tests/test_auth.py      # un fichier ; les arguments vont à pytest (-k, -x, …)
# équivalent sans le script :
docker compose --profile test run --rm api-test pytest -q [tests/test_auth.py]
docker compose --profile test rm -sf db-test   # arrêter Postgres ensuite
```

- Cible `test` du `api/Dockerfile` (l'image `api`, utilisée par `api` et `worker`, n'a pas pytest). Le code (`./api`) est monté en **lecture seule** sur `/srv/api` : modifier le code ne demande aucun rebuild ; seul un changement de `pyproject.toml` ou de `constraints.txt` réinstalle les dépendances.
- `db-test` : `postgres:16` (même image que `db`), `shared_buffers=16MB`, `max_connections=30`, `fsync=off`, données en tmpfs ; environ 50 Mio au repos. Il n'est lancé que par le profil `test` et ne touche pas au volume `pgdata`.
- Dépendances : roues précompilées seulement (`pip install --only-binary=:all: --no-cache-dir`), versions exactes dans `constraints.txt` (transitives comprises, pytest compris). numpy, scipy et scikit-learn sont **indispensables** : `app/services/clustering.py` les importe et l'API les charge au démarrage ; ils pèsent l'essentiel de l'image (≈ 380 Mio installés).
- Image de base : `python:3.12-slim` + roues précompilées, plutôt qu'une image publique contenant déjà numpy/scipy/scikit-learn (comparaison sur les tailles publiées, 2026-11-26) : il n'existe pas d'image officielle avec ces paquets ; `jupyter/scipy-notebook` fait ≈ 1,25 Go compressé et ses tags récents sont en Python 3.11 ; les autres images « scikit-learn » du Docker Hub sont communautaires et invérifiables. Les roues (≈ 380 Mio installés) sont plus légères et plus sûres.
- Mettre à jour les dépendances : élargir les bornes de `pyproject.toml`, puis régénérer `constraints.txt` depuis une image reconstruite sans contraintes (`pip install -r` sans `-c`, puis `pip freeze`), relancer les tests.

### Mémoire mesurée

Pic mémoire du container entier (anonyme + noyau, cache de pages exclu) au-dessus de son état de repos, ce container ayant au repos ≈ 500–560 Mio (claude, dockerd, containerd) ; mesures du 2026-11-26, Python 3.12-slim, cache de construction vide pour les builds :

| Commande | Avant (pip sans contraintes, pytest dans `api`) | Après |
|---|---|---|
| `docker compose build --no-cache` (dépendances installées par pip) | +190 Mio (36 s) | +165 Mio (59 s, `api-test`) |
| `docker compose build api worker` avec couches en cache | — | +75 Mio (23 s) |
| Suite complète (221 tests) | +196 Mio (20 s) | +246 Mio (26 s) avec Postgres léger |
| Un fichier (`tests/test_auth.py`, 23 tests) | — | +193 Mio (8 s) |

Postgres léger : ≈ 50 Mio au repos (`docker stats`). Je n'ai pas mesuré la configuration par défaut de Postgres sous la même charge, donc je ne chiffre pas son gain. Le gros du pic est le processus pytest (≈ 150 Mio de RSS une fois numpy, scipy et scikit-learn importés, contre ≈ 65 Mio pour l'API seule) et le moteur Docker pendant le build. Les mesures « avant » et « après » sont du même ordre : le gain est surtout un build sans compilation, reproductible (versions exactes) et qui ne réinstalle rien quand seul le code change.

**Limite non vérifiée** : ces mesures viennent d'un container de 2 Go, pas de 1 Go sans swap. Un total de ≈ 770 Mio (repos ≈ 520 + 250) tient sous 1 Go sur le papier, avec ≈ 250 Mio de marge, mais le repos d'un container varie (session `claude`, navigateur, autres processus).

**`/tmp` compte dans la limite** : dans un container de 1 Go, `/tmp` est un tmpfs imputé à la mémoire (des restes de pip/venv de plus de 400 Mio ont été observés chez le Reviewer). Vider `/tmp` avant de lancer (`find /tmp -mindepth 1 -delete`), et dans un container de 1 Go ne pas faire build et tests ensemble : construire d'abord, puis tester.

**Mémoire recommandée : 1,5 Go** ; en dessous de ≈ 1 Go la suite ne passe pas de façon fiable. Ne jamais lancer le build et les tests en même temps. Si la limite est atteinte :

1. Lancer fichier par fichier : `for f in api/tests/test_*.py; do scripts/test-api.sh tests/$(basename $f) || break; done` (le pic d'un fichier, +193 Mio, est proche de celui de la suite, +246 Mio : l'économie est modeste).
2. Construire l'image seule avant de lancer les tests (`docker compose --profile test build api-test`), sans autre commande lourde en parallèle.
3. Si un build à 1 Go échoue malgré tout, c'est que le container n'a pas la marge : augmenter la mémoire du Reviewer.
