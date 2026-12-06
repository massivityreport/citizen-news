# Contrat HTTP v2 — Citizen News

Contrat des routes de Citizen News V2 : chaque citoyen compose sa une de 10 sujets (poids égaux), modifiable jusqu'à 17 h ; à 17 h le serveur agrège et publie une une collective figée. Il fait foi pour le backend et le front, développés en parallèle. Produit : [citizen-news-brief-v2.md](citizen-news-brief-v2.md).

- Préfixe : `/api`. Corps et réponses en JSON (`Content-Type: application/json`).
- Authentification : cookie de session `httpOnly` (`cn_session`) posé par `POST /api/auth/verify`. Le front envoie les requêtes avec les cookies (`credentials: "include"`).
- Erreurs : `{"detail": "<message en français>"}` avec le code HTTP adapté. `429` pour la limitation de débit (en-tête `Retry-After` en secondes).
- Dates : ISO 8601 UTC (`2026-11-27T16:00:00Z`).
- **Heure de clôture** : 17:00 Europe/Paris (`EDITION_HOUR=17`, `EDITION_TIMEZONE=Europe/Paris`). `edition_date` est la date **locale** (`AAAA-MM-JJ`) du jour de la clôture ; c'est la clé de l'édition et son permalien (`/une/2026-11-27` côté front).
- **Compteurs d'approbation** : jamais dans une réponse destinée à un citoyen avant la publication (ni bassin, ni `/me/une`, ni erreur). Ils apparaissent dans l'édition publiée et dans le backoffice.
- **Remplacement net de V1** (décision de l'humain) : plus de vote, de halving, de `support`/`reason`, de `/api/topics/front`, `/api/vote/next`, `/api/votes*`, `/api/halving/config`. La migration 0009 a supprimé ces données.

**État** : toutes les routes décrites ci-dessous sont implémentées et testées (`api/tests/`) ; ce document décrit le comportement réel du backend. La V1 n'a plus aucune trace dans l'API (voir « Remplacement net de V1 » ci-dessus).

## Types communs

### Carte de sujet (`TopicCard`)

```json
{
  "id": 12,
  "title": "…",
  "summary": "…",
  "sources": [
    { "name": "Nom du média", "url": "https://…", "title": "Titre de l'article", "published_at": "2026-11-26T09:30:00Z" }
  ],
  "article_count": 9,
  "source_count": 5,
  "first_seen_at": "2026-11-25T18:00:00Z",
  "updated_at": "2026-11-26T09:30:00Z",
  "image_url": "https://cdn.example.org/photo.jpg",
  "theme": "politique"
}
```

`theme` : clé du thème du sujet (`api/config/themes.yaml`), classé par le modèle ; `null` tant qu'il n'est pas classé. `sources` : un média par entrée (son article le plus récent). `article_count` : tous les articles du sujet ; `source_count` : médias **distincts**. `updated_at` : dernière mise à jour du sujet (arrivée d'un article : le regroupement la recalcule à chaque rattachement, c'est la date de son article le plus récent ; test dans `test_topic_cards.py`). Plus de `support` ni de `reason`.

`image_url` : `string | null`, toujours présent. URL **https** d'une image de l'article, validée à l'ingestion : schéma https (mis en minuscules), hôte fait de lettres, chiffres, points et tirets (IDN conservé en punycode) ou IP littérale publique, port valide, sans identifiants, sans espace, caractère de contrôle, antislash ni `" ' < >`, 500 caractères au plus. Les hôtes locaux ou privés sont refusés (`localhost`, `*.localhost`, IP privées, loopback, link-local, réservées ou non spécifiées, IPv4 comme IPv6) : le navigateur du lecteur ferait la requête sur son propre réseau. Valeur : l'image de l'article le plus récent du sujet (`published_at` décroissant, les dates absentes en dernier, puis `id` décroissant ; contrairement à `sources`, `fetched_at` ne sert pas de repli) qui en a une ; `null` si aucun article n'en a.

**Hotlink uniquement** (décision de l'humain) : le serveur ne télécharge, ne copie ni ne met en cache aucune image, il ne garde que l'URL ; pas de proxy d'images. Le navigateur du lecteur charge l'image directement chez le média.

**Limites connues** : les images appartiennent aux médias (droits d'auteur des images tierces) ; charger une image depuis le média **révèle l'adresse IP du lecteur** (et son navigateur) à ce média. Pas de proxy ni de CSP dans cette version.

#### Source des images (ingestion)

Pour chaque entrée de flux, premier candidat valide parmi, dans l'ordre : `media:content` (`medium="image"` ou type `image/*`), `media:thumbnail`, enclosure de type `image/*`, première `<img src>` du contenu puis du résumé HTML. URL relative résolue contre le lien de l'article ; un candidat invalide passe au suivant, aucun ne fait échouer l'ingestion.

**Réingestion** : les articles déjà en base n'ont pas d'image. Quand un article existant a `image_url` à `NULL` et que son flux en fournit maintenant une valide, le cycle d'ingestion normal la renseigne (mise à jour de cette colonne seule : ni `topic_id`, ni `published_at`, ni regroupement). Une image déjà enregistrée n'est jamais remplacée. Les articles qui ont quitté les flux restent sans image ; il n'y a pas de commande de réingestion séparée.

## Bassin de sujets (implémenté)

### `GET /api/topics/{id}/articles` — public

Tous les articles d'un sujet (plusieurs par média), du plus récent au plus ancien, 500 au plus : `{ "topic_id": 12, "articles": [ {"name", "url", "title", "published_at"} ] }` (même forme que `sources`). Aucun compteur. `404 {"detail": "Sujet introuvable."}` si le sujet a été supprimé (la page du sujet affiche alors les sources figées de l'édition) · `Cache-Control: public, max-age=60`.

### Notifications (Web Push) — `/api/push/*`, publiques

Le navigateur s'abonne auprès de son service de push (Google, Mozilla, Apple, Microsoft) avec notre clé publique VAPID, puis nous confie son abonnement. Le worker envoie, chiffré (RFC 8291) et signé (VAPID, RFC 8292) : « la une citoyenne est parue » dans la minute qui suit la clôture (une fois par édition, seulement aux abonnements antérieurs à la publication, jamais plus de 6 h après), et le rappel à l'heure choisie (9, 12 ou 16 h, heure de Paris, dans la première demi-heure, une fois par jour, tant que l'édition est ouverte ; sauté si le compte lié a déjà une une complète). Abonnement anonyme possible ; avec une session, il est lié au compte.

| Route | Réponse |
|---|---|
| `GET /api/push/config` | `{ "enabled": bool, "public_key": "<base64url>" \| null, "reminder_hours": [9, 12, 16] }` · `Cache-Control: public, max-age=300` |
| `PUT /api/push/subscription` | corps `{ "endpoint": "https://…", "keys": {"p256dh", "auth"}, "publication": bool, "reminder_hour": 9 \| 12 \| 16 \| null }` → `200 { "publication", "reminder_hour" }` (crée ou met à jour, clé : `endpoint`) · `422` endpoint hors des services de push connus (https, port 443), clés mal formées, heure non proposée · `503` notifications non activées (`VAPID_PRIVATE_KEY` absente) · `429` au-delà de `RATE_LIMIT_PUSH_PER_IP` (30) écritures par IP et par fenêtre |
| `DELETE /api/push/subscription` | corps `{ "endpoint" }` → `204`, même si l'abonnement n'existe plus |

L'`endpoint` est une URL-capacité (qui la connaît peut pousser vers ce navigateur) : il ne sort jamais du serveur. Un service de push qui répond `404`/`410` retire l'abonnement ; 20 échecs d'affilée aussi.

### `GET /api/topics/pool?tab=random|recent|theme&seed=<chaîne>&theme=<clé>` — public

`seed` : 8 à 64 caractères `[A-Za-z0-9_-]`. Sujets du jour = bassin de l'édition `edition_date` : au moins 2 médias distincts (`min_sources_for_front`) parmi les articles datés depuis la veille de l'édition à `POOL_START_HOUR` h (12, heure locale), et au plus jusqu'à la clôture. Début fixe : un sujet entre dans le bassin mais n'en sort pas avant la clôture ; le bassin repart avec l'édition suivante. `article_count` et `source_count` des cartes comptent, eux, tous les articles du sujet. Réponse (plafond 300 items, pas de pagination) :

```json
{ "edition_date": "2026-11-27", "closes_at": "2026-11-27T16:00:00Z", "open": true, "total": 42, "items": [ { /* TopicCard */ } ],
  "themes": [ { "key": "politique", "label": "Politique", "count": 7 }, { "key": "sport", "label": "Sport", "count": 3 } ] }
```

Chaque TopicCard porte `theme` : la clé de son thème (`api/config/themes.yaml`), ou `null` tant que le sujet n'est pas classé (ou si sa clé a quitté le fichier). `themes` : les thèmes **non vides** du bassin entier (quel que soit l'onglet), dans l'ordre du fichier, avec leur nombre de sujets ; `[]` quand rien n'est classé (`THEMES_ENABLED=false`).

- `random` (défaut) : tri par `sha256(seed + ":" + topic_id)` (stable pour une même graine, différent d'une graine à l'autre, sans pondération). `seed` **obligatoire** pour `random` (`422` sinon). Le **client** garde la graine (stockage du navigateur, une par session de navigation) et la liste des sujets déjà vus : il présente d'abord les vus dans l'ordre de passage, puis les non vus dans l'ordre du serveur ; un nouveau sujet s'insère ainsi au hasard parmi les non vus.
- `recent` : `updated_at` décroissant, puis `id` décroissant.
- `theme` : les sujets **classés** du bassin, même ordre que `recent` ; avec `theme=<clé>`, ceux de ce thème seulement. `theme` n'est accepté qu'avec `tab=theme` et doit être une clé du fichier (`422` sinon). Le front fait une seule requête sans `theme` et filtre lui-même (les compteurs de `themes` donnent les puces). Remplace l'ancien onglet `radar` (`422` désormais).

Les sujets déjà dans la une de l'utilisateur restent dans la liste (le client les marque « Dans ma une »). Aucun compteur d'approbation.

Précisions : `total` = nombre de sujets de l'onglet (`items` est plafonné à 300) ; `edition_date`, `closes_at` et `open` sont ceux de la une en cours (voir ci-dessous). `seed` invalide ou `tab` inconnu → `422`. Réponse `Cache-Control: no-store` (elle dépend de la graine et de l'heure). Un article compte pour la fenêtre par sa date `published_at`, à défaut `fetched_at`.

**Calendrier de l'édition.** Avant la clôture d'un jour sans édition publiée : `edition_date` = jour local, `open: true`. Dès l'heure de clôture sans édition publiée : même `edition_date`, `open: false` (période de publication, même si le worker est en retard). Une fois l'édition du jour local publiée : `edition_date` = lendemain, `open: true`, `closes_at` = demain 17:00 locale. 17:00 Paris = 15:00 UTC l'été, 16:00 UTC l'hiver.

## Une personnelle (implémenté)

Session citoyenne requise (`cn_session`), `401` sinon. La une est celle de l'édition en cours (`edition_date` ci-dessus). Un compte = une une par `edition_date` (unicité en base : `selections`). 10 places au plus, sans ordre ni poids, moins de 10 autorisé.

Corps commun (« une ») : `{ "edition_date": "2026-11-27", "closes_at": "2026-11-27T16:00:00Z", "open": true, "topic_ids": [12, 7], "last_added_at": "2026-11-27T09:12:00Z" }` (ordre d'ajout, sans compteur). `last_added_at` : date du dernier ajout encore présent dans la une (`null` si elle est vide) ; un retrait ne la change pas. Le front l'affiche quand il demande au citoyen de choisir entre sa une enregistrée et un brouillon (« composée le … à … »).

| Route | Effet |
|---|---|
| `GET /api/me/une` | `200` → une |
| `PUT /api/me/une` `{"topic_ids": [...]}` | remplace toute la une (dédoublonnés, ≤ 10 après dédoublonnage, sujets existants — le bassin n'est pas exigé ici) ; plus de 10, identifiant invalide ou sujet inconnu → `422` · `200` → une |
| `PUT /api/me/une/topics/{id}` | ajoute un sujet (idempotent, même hors bassin s'il est déjà dans la une) ; une pleine → `409 "Votre une est complète"` ; sujet inconnu → `404` ; sujet existant mais hors bassin → `422 "Ce sujet n'est plus au bassin du jour"` · `200` → une |
| `DELETE /api/me/une/topics/{id}` | retire (idempotent) · `200` → une |
| `GET /api/me/unes?limit=20&before=AAAA-MM-JJ` | **mes unes passées** (éditions closes : tout sauf l'édition ouverte), de la plus récente à la plus ancienne, `limit` éditions par page (1–100, 20 par défaut), `before` exclusif (`422` si invalide) · `200` → `{"items": [{"edition_date": "2026-12-01", "published": true, "participants": 12, "topics": [{"topic_id": 3, "title": "…", "rank": 2}, {"topic_id": 8, "title": "…", "rank": null}]}], "next_before": "2026-12-01"}`. Privé : le compte de la session seulement. `rank` : rang du sujet dans la une citoyenne publiée, `null` s'il n'y est pas entré ; `published: false` (et `participants: null`) pour une édition close en attente de publication. Titre : celui, figé, de l'édition publiée quand le sujet y est entré, sinon le titre courant du sujet. `next_before` : à passer en `before` pour la page suivante, `null` à la dernière. |
| `POST /api/me/une/merge` `{"topic_ids": [...]}` | fusionne sans écraser : l'existant reste, les nouveaux s'ajoutent jusqu'à 10 places, sujets inconnus ou hors bassin ignorés (ainsi que ceux qui ne tiennent plus dans les 10 places : ils comptent dans `ignored` ; un sujet déjà présent n'est ni ajouté ni ignoré) ; plus de 10 identifiants distincts → `422` · `200` → `{"added": 2, "ignored": 1, "une": {…}}` |

Toute écriture : `409 {"detail": "La clôture est passée, la une du jour n'est plus modifiable"}` si `open` est faux. `open` est faux dès l'heure de clôture, même si le worker est en retard ; il redevient vrai (pour l'édition suivante, une vide) quand l'édition du jour est publiée.

**Édition ciblée : une seule règle, `target_edition(session, now)`** (`services/edition_calendar.py`), utilisée par `edition_state`, l'aperçu admin, les `approvals` de `/api/admin/topics` **et** `close_due_edition`. Parmi les dates **en attente** (clôture passée, non publiées), elle vaut **la plus ancienne qui a des unes enregistrées** ; sinon **la plus récente** (édition vide, **pas d'édition fantôme** pour les jours manqués entre-temps). Un jour échu avec des unes n'est **jamais sauté** : la clôture publie la cible, puis le calendrier s'appuie sur la dernière édition publiée (les dates intermédiaires sans unes qui la précèdent ne sont plus en attente), et la cible suivante est publiée au tick d'après (une édition par minute jusqu'au rattrapage). Tant qu'une cible existe : `open: false`, ses unes enregistrées restent lisibles (`GET /api/me/une`) et aucune écriture n'est possible, même si le retard dépasse minuit ou dure plusieurs jours ; l'édition suivante s'ouvre une fois la dernière due publiée. Une date due n'est « en attente » que s'il existe déjà une édition publiée plus ancienne (tous les jours après la dernière édition publiée, dont la clôture est passée) ou, avant toute édition, si des unes sont enregistrées pour cette date (pas d'édition fantôme au premier lancement). Au premier lancement, une fois la clôture du jour passée sans rien à publier, l'édition du lendemain s'ouvre aussitôt (`edition_date` = lendemain, `open: true`) : ni édition fantôme, ni période morte jusqu'à minuit. `pending_editions(session, now)` expose ces dates (la plus ancienne d'abord) ; l'aperçu admin est donc toujours l'édition que le prochain tick publiera.

**Clôture et sujets hors bassin.** `PUT /api/me/une` accepte des sujets existants hors bassin, mais la clôture ne compte que les sujets du bassin **de l'édition close** (`eligible_pool`, bornée à sa clôture : un worker en retard ne compte aucun article daté après) : les autres restent dans la une du citoyen sans rien totaliser. Comme un sujet ne sort pas du bassin pendant la journée, tout sujet ajouté depuis le bassin compte. Les articles datés de plus d'1 h dans le futur sont ignorés. Limitation de débit sur les écritures (par compte, `429` avec `Retry-After` ; `RATE_LIMIT_UNE_WRITES_PER_ACCOUNT` par `RATE_LIMIT_UNE_WINDOW_SECONDS`, 60 par minute par défaut ; la lecture n'est pas limitée). Les écritures d'un même compte sont sérialisées (verrou sur le compte) : la limite de 10 ne peut pas être dépassée par des requêtes simultanées. Réponses `Cache-Control: no-store`. Les identifiants de `topic_ids` sont des entiers positifs (`422` sinon).

## Éditions publiées (implémenté)

Édition :

```json
{ "date": "2026-11-26", "published_at": "2026-11-26T16:00:03Z", "participants": 120, "ai_participants": 16,
  "topics": [ { "rank": 1, "topic_id": 12, "title": "…", "summary": "…",
                "sources": [ { "name": "…", "url": "…", "title": "…", "published_at": "…" } ],
                "source_count": 5, "article_count": 9, "approvals": 80, "proportion": 0.667, "image_url": "https://…" } ] }
```

Capture **figée** (titre, résumé, sources, nombre de médias… copiés à la clôture, ne changent plus ; `topic_id` vaut `null` si le sujet a été supprimé depuis). 0 à 10 `topics` : seuls les sujets avec ≥ 1 approbation. `proportion = approbations / participants` ; arrondie à 3 décimales dans les réponses (valeur exacte conservée en base ;) `participants` = nombre de comptes ayant enregistré une une **non vide**, utilisateurs IA compris ; `ai_participants` = dont les utilisateurs IA (voir « Utilisateurs IA »). Sans participants, l'édition est publiée quand même (`topics: []`, `participants: 0`).

| Route | Réponse |
|---|---|
| `GET /api/edition/current` — public | `{ "edition": Édition \| null, "next_close_at": "…Z", "server_time": "…Z", "day_starts_at": "…Z", "composers": int \| null }` (`null` avant la première édition ; `next_close_at` = prochaine heure de clôture strictement après `server_time`, même si le worker est en retard ; `day_starts_at` = début de la « journée » qui finit à `next_close_at`, `DAY_START_HOUR` h locale (4) du même jour : avant, c'est le « soir » et l'accueil met la une publiée en avant, après il pousse la composition ; `composers` = citoyens (utilisateurs IA exclus) ayant déjà une une non vide pour l'édition ouverte, `null` sous `COMPOSERS_DISPLAY_THRESHOLD` (50) ou si aucune édition n'est ouverte — un nombre de participants, jamais un compteur par sujet ; `Cache-Control: no-store`) |
| `GET /api/editions/{date}` — public | Édition · `404 {"detail": "Édition introuvable."}` (permalien stable) · date mal formée `422` · `Cache-Control: public, max-age=30` |
| `GET /api/editions?limit=30` — public | `limit` 1–100 · `{ "items": [ {"date", "published_at", "participants", "ai_participants", "topic_count"} ] }`, plus récentes d'abord · `Cache-Control: public, max-age=30` |

## Agrégation et clôture (implémenté)

**Agrégation** — une seule fonction, `aggregate(session, edition_date, now)` : score d'un sujet = nombre de comptes l'ayant dans leur une ; seuls les sujets éligibles à la clôture comptent (bassin) ; égalités départagées par `source_count` décroissant, puis `updated_at` le plus récent, puis `id` croissant (déterministe) ; les 10 premiers (score ≥ 1) forment la une ; rangs 11–20 pour l'aperçu admin. Elle rend le classement complet, les participants, les groupes d'égalité et le critère qui a départagé. La clôture **et** l'aperçu admin appellent exactement cette fonction.

`aggregate(session, edition_date, now, *, top=10, extra=10)` (`app/services/aggregation.py`) n'écrit rien et rend un `Aggregation` (dataclasses) : `participants`, `ranking` (tous les sujets de score ≥ 1, `RankedTopic` : `rank`, `topic_id`, `score`, `proportion` = score / participants, données de publication captées — titre, résumé, sources, `source_count`, `article_count`, `image_url`, `updated_at` —, `tied_with`, `broken_by`), `topics` (rangs 1–`top`), `next` (rangs suivants, `extra`) et `ties` (`TieGroup` : `approvals`, `topic_ids`, `broken_by`, `crosses_cut`). `broken_by` d'un groupe d'égalité = le critère le plus profond nécessaire pour ordonner tout le groupe (`source_count` < `updated_at` < `id`) ; `crosses_cut` = le groupe a des sujets dans la une et hors de la une (coupure 10/11). Nombre de requêtes constant (participants, bassin, scores, sujets, cartes). Les participants sont les comptes ayant au moins un sujet dans leur une du jour, sujets hors bassin compris.

**Clôture** — `close_due_edition(session, now)`, appelée par le worker (`python -m app.cli run`, vérification **chaque minute**, tick séparé de l'ingestion de 15 min) : au premier passage après l'heure locale de clôture, s'il n'existe pas d'édition pour `edition_date`, agrège et publie. Idempotente et atomique (une transaction ; verrou advisory ou contrainte unique sur `editions.edition_date` : deux workers simultanés → une seule édition). Rattrape un retard (worker arrêté des heures ou des jours : publie `target_edition`, voir « Édition ciblée » : chaque jour échu avec des unes est publié à son tour, un par tick ; les jours échus sans unes ne donnent pas d'éditions fantômes, seule la plus récente est publiée vide). Horloge injectable (`now`) ; tests à l'heure d'été (17:00 locale = 15:00 UTC l'été, 16:00 UTC l'hiver).

Détails d'implémentation (`app/services/edition_close.py`) : `target_edition` choisit la date à publier (la plus ancienne échue avec des unes, sinon la plus récente) ; les jours sans unes qui la précèdent ne produisent rien, et le calendrier passe à la suite car il s'appuie sur la dernière édition publiée. Verrou `pg_advisory_xact_lock` puis nouvelle vérification sous verrou ; la contrainte unique `editions.edition_date` est le filet (conflit = pas de seconde édition). L'édition et ses `edition_topics` s'insèrent dans une seule transaction (échec = rien de publié, le tick suivant réessaie). `published_at` = l'horloge `now` du tick. Après publication, l'ingestion peut modifier les sujets : l'édition ne change plus. Course à 17 h : toute écriture de une (`PUT`, `PUT/DELETE topics`, `merge`, fusion du brouillon à la vérification) prend d'abord `pg_advisory_xact_lock_shared` sur la même clé que la clôture (exclusive), puis lit l'état de l'édition, puis verrouille la ligne du compte (ordre fixe, pas d'interblocage). Une écriture en vol fait attendre la clôture, donc elle est comptée ; une écriture qui démarre pendant la clôture attend, voit l'édition publiée et écrit sur le lendemain. Le verrou ne dure que la courte transaction de l'écriture. Participants et scores sont lus dans une seule requête (un seul instantané) : jamais de `proportion` > 1, même pour l'aperçu.

## Utilisateurs IA (implémenté)

Seize comptes `is_ai`, un par cluster de la typologie de [Cluster17](https://cluster17.com/les-clusters/) (dont ils sont **inspirés** ; portraits dans `api/config/ai_personas.yaml`). Ils servent d'a priori tant que les citoyens sont peu nombreux : chacun compose une une (≤ 10 sujets du bassin, avec une raison courte par sujet) `AI_UNE_LEAD_MINUTES` (60) minutes avant la clôture, et **compte comme un participant**. Leur poids devient négligeable quand les citoyens sont nombreux. Personne ne peut se connecter en leur nom (`POST /api/auth/verify` refuse leur domaine `ia.citizen-news.invalid` : `400`). Le modèle est un modèle LiteLLM quelconque (`AI_MODEL`) ; désactivés par défaut (`AI_USERS_ENABLED`). L'aperçu admin et les éditions exposent `ai_participants` (dont IA).

### `GET /api/ia` — public

`200` → `Cache-Control: public, max-age=30`

```json
{ "source": {"name": "Cluster17", "url": "https://cluster17.com/les-clusters/"},
  "edition_date": "2026-11-26", "current_edition_date": "2026-11-27",
  "users": [ { "key": "cluster-08", "cluster": 8, "name": "Les Centristes",
               "display_name": "Utilisateur IA · Cluster 8 « Les Centristes » (inspiré par Cluster17)",
               "share": 6, "url": "https://cluster17.com/les-clusters/cluster-8/", "portrait": "…",
               "picks": [ {"topic_id": 12, "title": "…", "reason": "…", "rank": 3} ],
               "composed_today": true } ] }
```

- `users` : les 16 personas, dans l'ordre des clusters, même si leur compte n'existe pas encore (`picks: []`).
- `picks` : leur une pour `edition_date`, **la dernière édition publiée** (`null` avant la première ; titres actuels des sujets, les sujets supprimés disparaissent). `rank` : rang dans la une collective publiée, `null` hors de la une.
- `composed_today` : leur une de l'édition en cours (`current_edition_date`) est enregistrée. Son **contenu** n'est jamais exposé avant la clôture (pas d'influence sur les citoyens, comme les compteurs).

## Authentification (lien magique)

### `POST /api/auth/magic-link`

Requête : `{"email": "a@example.org", "draft": {"topic_ids": [12, 7]}}` — `draft` optionnel (≤ 10 sujets, `422` au-delà ; dédoublonné et validé côté serveur).

Le serveur garde le brouillon **avec le jeton** (jamais dans l'URL ; supprimé quand le jeton est consommé ou purgé : colonne `login_tokens.draft`).

- `202` **toujours** (identique avec ou sans brouillon) (corps `{}`), que le compte existe ou non, sans révéler l'un ou l'autre. Un compte est créé à la vérification du premier lien.
- `422` e-mail mal formé · `429` limitation de débit.

### `POST /api/auth/verify`

Requête : `{"token": "…"}` (jeton à usage unique, durée de vie limitée).

- `200` → `{"email": "a@example.org", "draft": {"added": 2, "ignored": 1, "conflict": null} | null}` : si l'édition est ouverte et qu'un brouillon est attaché, il est fusionné (règle de `/api/me/une/merge`) dans la une du compte, même si le navigateur est différent, **sauf si le compte a déjà une une non vide pour cette édition et que le brouillon apporterait des sujets** (au bassin, absents de la une) : alors **rien n'est écrit** et `draft` vaut `{"added": 0, "ignored": n, "conflict": {"edition_date": "2026-11-27", "une_count": 10, "une_last_added_at": "2026-11-26T17:11:00Z", "topic_ids": [4, 5]}}` (`topic_ids` : ce que le brouillon apporterait, dans son ordre). Le client demande au citoyen : garder sa une (le brouillon est abandonné), la remplacer (`PUT /api/me/une`) ou fusionner (`POST /api/me/une/merge`). Brouillon déjà entièrement dans la une → aucun conflit, rien d'écrit. Édition fermée → brouillon ignoré, `draft: null`. Si la fusion échoue (panne), la connexion réussit quand même avec `draft: {"added": 0, "ignored": n, "conflict": null}`. En-tête `Set-Cookie` de session `httpOnly` (`SameSite=Lax`, `Secure` hors développement).
- `400` jeton invalide, expiré ou déjà utilisé · `429`.

### `POST /api/auth/logout`

- `204`, supprime le cookie de session (idempotent).

### `GET /api/me`

- `200` → `{"email": "a@example.org"}`
- `401` sans session.

## Avis (`POST /api/feedback`) — public

Requête : `{"kind": "problem"|"idea"|"other" (optionnel, "other" par défaut), "message": "…", "email": "a@example.org", "page_name": "Accueil", "page_url": "/une/2026-11-26", "screen": "390x844", "recent_actions": [{"type": "page", "at": "2026-11-27T10:00:00.000Z", "page": "/archives"}]}`.

- `message` : 1 à 2000 caractères après suppression des espaces de bord. `page_name` ≤ 200, `page_url` ≤ 500, chemin du site sans paramètres (commence par un seul `/`, sans `?`, `#`, espace, `\` ni caractère de contrôle ; `422` sinon), `screen` = `LxH` (4 chiffres au plus chacun). Le navigateur est l'en-tête `User-Agent` (tronqué à 300).
- `recent_actions` (optionnel, absent si l'utilisateur ne joint pas son parcours) : tableau de **20 éléments au plus** (`422` au-delà, pas de troncature silencieuse), chacun `{"type": "page"|"topic_added"|"topic_removed"|"login", "at": <horodatage ISO, 40 car. max>, "page": <chemin du site sans paramètres, même règle que `page_url`, 500 max, type page seulement>, "topic_id": <entier, types topic_* seulement>}` ; aucun autre champ.
- **E-mail** : avec une session, l'adresse du compte est utilisée et le champ `email` du client est **ignoré** ; sans session, `email` est obligatoire et son format vérifié (`422` sinon).
- `201 {}` si enregistré (table `feedback`, colonne `recent_actions` JSON nullable : le parcours récent, `NULL` s'il n'est pas joint) · `422` requête invalide · `429` + `Retry-After` au-delà de `RATE_LIMIT_FEEDBACK_PER_EMAIL` (5) par adresse et `RATE_LIMIT_FEEDBACK_PER_IP` (10) par IP, sur `RATE_LIMIT_WINDOW_SECONDS`. Les requêtes invalides ne consomment pas le quota.

## Admin

Backoffice derrière un mot de passe unique (`ADMIN_PASSWORD`), sans comptes ni rôles. Toutes les routes `/api/admin/*` répondent avec `Cache-Control: no-store` et `X-Robots-Tag: noindex`. Les messages d'erreur sont `{"detail": "<message en français>"}`.

**Cookie `cn_admin`** : posé par `login`, `httpOnly`, `SameSite=Lax`, `Secure` si `COOKIE_SECURE=true`, `Path=/api/admin` (le navigateur ne l'envoie qu'aux routes admin), `Max-Age` = `ADMIN_SESSION_HOURS` (8 h par défaut). Valeur : jeton aléatoire, seul son SHA-256 est stocké (table `admin_sessions`). Indépendant de la session citoyenne : `cn_session` ne donne aucun accès admin, `cn_admin` n'en donne aucun aux routes citoyennes.

**Protection** : toute route admin autre que `login`/`logout` exige un `cn_admin` valide et non expiré (dépendance `require_admin`, appliquée au routeur `admin.protected`) ; sinon `401 {"detail": "Authentification administrateur requise"}`. Une route qui reçoit un 401 du backoffice ramène le front à la connexion.

### `POST /api/admin/login`

Requête : `{"password": "…"}` (1024 caractères au plus).

- `200` → `{"authenticated": true}` et `Set-Cookie: cn_admin=…`.
- `401` → `{"detail": "Mot de passe incorrect"}` (message unique), sans cookie.
- `422` corps invalide · `429` trop de tentatives (par IP : `RATE_LIMIT_ADMIN_LOGIN_PER_IP`, 10 par `RATE_LIMIT_ADMIN_LOGIN_WINDOW_SECONDS`, 900 s), avec `Retry-After` en secondes. Les tentatives réussies comptent aussi.

### `POST /api/admin/logout`

- `204`, supprime la session côté serveur et le cookie (idempotent, même sans session).

### `GET /api/admin/me`

- `200` → `{"authenticated": true}` · `401` sans session valide.

### Sources (`/api/admin/sources`)

Les sources médias sont gérées en base : **la base est la référence**, `api/config/feeds.yaml` ne sert qu'à l'initialiser (voir `api/README.md`). Toutes ces routes exigent une session admin (`401` sinon, y compris avec une session citoyenne). Source :

```json
{ "id": 3, "name": "Le Monde", "feed_url": "https://…/rss.xml", "active": true, "article_count": 42, "last_article_at": "2026-11-26T09:30:00Z" }
```

`last_article_at` : `string | null`, le plus récent des articles de la source, par `published_at`, ou `fetched_at` (date de récupération) pour un article sans date, comme le regroupement ; `null` sans article. `article_count` compte tous les articles, source active ou non.

| Route | Effet |
|---|---|
| `GET /api/admin/sources` | `200` → tableau de sources, trié par nom (sans casse) puis `id`. Une seule requête SQL (jointure + agrégats). |
| `GET /api/admin/sources/{id}` | `200` → une source · `404` `Source introuvable.` |
| `POST /api/admin/sources` | Corps `{"name", "feed_url"}`. `201` → la source créée (active). Voir ci-dessous. |
| `POST /api/admin/sources/{id}/deactivate` | `200` → la source, `active: false`. Idempotent. **Garde** les articles et les sujets ; l'ingestion ne lit plus ce flux. `404` si inconnue. |
| `POST /api/admin/sources/{id}/reactivate` | `200` → la source, `active: true`. Idempotent. `404` si inconnue. |
| `DELETE /api/admin/sources/{id}?confirm=<n>` | Suppression **définitive**. `confirm` (entier ≥ 0, obligatoire) doit être le nombre d'articles qui disparaissent (`article_count`). `200` → `{"id", "deleted_articles"}` · `409` si `confirm` ne correspond pas (rien n'est supprimé ; le message donne le vrai nombre) · `404` · `422` si `confirm` manque ou n'est pas un entier. |

**Ajout** (`POST`). Le nom est nettoyé (espaces et caractères de contrôle) : 1 à 100 caractères. L'URL : `http` ou `https` seulement, 2048 caractères au plus, sans espace ni `\`, sans identifiants (`user:pass@`) ; schéma et hôte sont mis en minuscules, le fragment (`#…`) est retiré (même forme normale pour `feeds.yaml` et les suppressions : une variante de casse n'est ni un doublon ni une recréation). Ordre des contrôles, le premier qui échoue répond :

1. `422` entrée invalide (nom vide ou trop long, schéma, identifiants, URL trop longue…), message précis en français ; aucune requête réseau.
2. `409` `Cette source existe déjà (elle est peut-être désactivée).` (doublon d'URL, source désactivée comprise) ; aucune requête réseau.
3. Le serveur récupère l'URL (garde SSRF ci-dessous). Échec, quelle qu'en soit la cause (adresse refusée, hôte inconnu, injoignable, délai, statut HTTP ≠ 200, trop de redirections, réponse trop volumineuse) : `422` avec **un seul message** : `Cette adresse est refusée ou injoignable. Vérifiez l'adresse du flux.` Ni l'adresse résolue ni la cause ne sont renvoyées : l'API ne permet pas de sonder le réseau interne.
4. Le contenu doit être un flux lisible avec **au moins un article valide** : sinon `422` `Cette adresse ne renvoie pas un flux RSS ou Atom lisible.` ou `Ce flux ne contient aucun article exploitable.` (un document XML bien formé mais vide, comme un sitemap, ne prouve pas que c'est un flux). Rien n'est enregistré.

Ré-ajouter l'URL d'une source supprimée définitivement est permis ; elle quitte alors la liste des suppressions.

**Garde SSRF** (le serveur va chercher l'URL). Appliquée à l'URL et à **chaque** redirection (suivies à la main, 5 au plus, schéma http(s) seulement, `Location` revérifiée) :

- hôte : nom DNS ordinaire ou IP littérale publique ; `localhost` et `*.localhost` refusés ; formes d'IP exotiques (`2130706433`, `0x7f000001`, `127.1`) refusées ;
- le nom est résolu **une fois** et **toutes** les adresses doivent être publiques : refus des adresses privées, loopback, link-local (dont `169.254.169.254`, métadonnées cloud), non spécifiées (`0.0.0.0`, `::`), partagées (`100.64/10`), réservées, multicast, IPv6 locales (`::1`, `fe80::`, `fc00::`) et IPv6 qui encapsulent une IPv4 (mappées `::ffff:10.0.0.1`, NAT64 `64:ff9b::7f00:1`, SIIT `::ffff:0:127.0.0.1`, compatibles `::127.0.0.1`, 6to4 `2002:7f00:1::` : jugées comme l'IPv4 qu'elles contiennent), préfixe NAT64 local `64:ff9b:1::/48`, site-local `fec0::/10`, `192.0.0.0/24` ;
- la connexion se fait vers l'IP validée (en-tête `Host` et SNI/certificat TLS conservés) : une réponse DNS qui change entre la vérification et la connexion (DNS rebinding) ne détourne pas la requête ;
- variables proxy de l'environnement ignorées ; réponse non compressée (`Accept-Encoding: identity`) ; 10 s au total, 5 Mo au plus ;
- la même garde protège l'ingestion périodique de chaque source (celles de `feeds.yaml` comprises), pas seulement l'ajout ;
- limite : la résolution DNS (`getaddrinfo`) n'a pas de délai propre, le délai de 10 s n'est vérifié qu'entre les étapes.

**Suppression** : les articles partent en cascade, l'URL est mémorisée dans `deleted_sources` pour que l'initialisation depuis `feeds.yaml` ne recrée pas la source. Un sujet qui perd des articles n'est pas supprimé (ses sélections et ses éditions publiées sont conservées) : s'il lui reste moins de médias distincts que le minimum pour le bassin, ou plus aucun article, il n'en fait plus partie ; son titre et son résumé ne changent qu'au prochain regroupement qui lui rattache un article : un sujet mixte garde donc, après la suppression, un titre calculé avec l'ancien article.

### Statistiques (`GET /api/admin/stats`)

Page d'accueil du backoffice. Derrière la session admin (`401` sinon, y compris avec une session citoyenne). **Comptes agrégés uniquement** : ni identifiant de compte, ni adresse. Réponse :

```json
{
  "last_24h": {"articles": 12, "selections": 61},
  "total":    {"articles": 1830, "selections": 940},
  "pool_now": 61,
  "series": [{"date": "2026-10-29", "articles": 7, "selections": 22, "pool": 98}, …]
}
```

`selections` = lignes de sélection (sujets mis en une), datées par `selections.created_at` (même fenêtre et mêmes jours UTC que les articles) ; un compte enregistre au plus une une par jour, d'où l'absence d'un compteur de participants distinct. `pool_now` = sujets dans le bassin de l'édition en cours de composition (`eligible_pool`). `pool` = sujets dans le bassin à la clôture de l'édition de cette date (`EDITION_HOUR`, heure locale), **reconstitué avec la règle actuelle** (`pool_history`, articles déjà récupérés à cet instant seulement) ; `null` tant que la clôture du jour n'est pas passée. Plus de `votes` ni de `voters` (V1).

- **Fenêtre « 24 h »** : glissante, `[maintenant − 24 h, maintenant]` (bornes incluses), horloge du serveur (injectable dans les tests).

### Bassin (`GET /api/admin/pool`)

Suivi du bassin, derrière la session admin. Les bassins passés sont **rejoués avec la règle actuelle** (`pool_history`) à chacune des 14 dernières clôtures, avec les seuls articles déjà récupérés à cet instant ; « maintenant » est le bassin réel de l'édition en cours de composition (`eligible_pool`). Âge d'un sujet = temps écoulé depuis son premier article. Tranches : `lt_1d` (< 1 jour), `d1_2`, `d2_4`, `d4_plus` (4 jours et plus). Nombre de requêtes constant.

```json
{
  "now": "…Z", "start_hour": 12, "min_sources": 2, "current_size": 61,
  "days": [{"edition_date": "2026-12-05", "closes_at": "…Z", "pool": 61, "entered": 48, "stayed": 13, "left": 66,
            "ages": {"lt_1d": 41, "d1_2": 12, "d2_4": 5, "d4_plus": 3}}],
  "by_age": [{"bucket": "d4_plus", "topics": 3, "avg_articles": 17.6, "avg_sources": 7.6, "avg_window_articles": 3.3, "avg_window_sources": 2.7}],
  "oldest": [{"id": 7, "title": "…", "first_seen_at": "…Z", "age_hours": 120.0, "article_count": 16, "source_count": 9,
              "window_articles": 3, "window_sources": 3, "days_in_pool": 5}],
  "oldest_articles": [{"topic_id": 7, "date": "…Z", "media": "Le Monde", "title": "…", "url": "https://…"}]
}
```

`days` : du plus ancien au plus récent ; `entered` / `stayed` / `left` par rapport à la clôture précédente. `by_age`, `oldest` (25 au plus, les plus anciens d'abord) et `oldest_articles` (articles datés dans la fenêtre des 5 plus anciens) portent sur le bassin actuel ; `window_*` = articles et médias datés depuis le début du bassin (la veille à `start_hour` h) ; `days_in_pool` = nombre des 14 clôtures où le sujet était dans le bassin.
- **Articles** : comptés selon la date d'**ingestion** (`articles.fetched_at`, posée à l'insertion, jamais modifiée), pas la date de publication.
- **`series`** : exactement 30 entrées, un jour UTC chacune, de J−29 à aujourd'hui **compris** (aujourd'hui est une journée UTC partielle), ordre croissant, jours vides à `0`. Les éléments plus anciens ne figurent pas dans la série mais sont comptés dans `total`.
- Calculé en base par des requêtes agrégées (nombre constant, quel que soit le volume) ; index `ix_articles_fetched_at` (migration 0008).

### Articles et sujets (lecture seule)

Routes sous `/api/admin`, toutes derrière la session admin (`401` sinon, y compris avec une session citoyenne). **Aucune réponse ne contient d'adresse e-mail, de hash ni de donnée personnelle, à une exception : les routes `/api/admin/feedback` (section « Avis (admin) »), qui renvoient l'e-mail laissé par le visiteur** (un test parcourt les autres réponses et échoue si une adresse y apparaît).

**Pagination** (`/articles`, `/topics`) : `page` (≥ 1, 100 000 au plus, défaut 1) et `page_size` (1 à 200, défaut 50) ; hors bornes → `422`. Réponse `{"items": […], "total": <n>, "page": <p>, "page_size": <s>}`. Une page au-delà de la dernière répond `200` avec `items: []` et le vrai `total`. Pagination et tri sont faits par le serveur (`LIMIT/OFFSET` + un `COUNT`), jamais en mémoire. Tout paramètre invalide → `422 {"detail": "Requête invalide (champ : …)"}` (ou un message précis pour les dates).

**Tri** : `sort` et `order` (`asc`/`desc`) sont des listes blanches strictes (`422` sinon) ; l'`ORDER BY` vient d'une table fermée du serveur, jamais de l'entrée. Ordre total : l'`id` départage les égalités (même sens que `order`) ; les valeurs absentes (article sans date, article non regroupé) viennent **toujours en dernier**, dans les deux sens.

#### `GET /api/admin/articles`

Paramètres : `page`, `page_size`, `sort` = `date` (défaut, `published_at`) | `source` (nom, sans casse) | `topic` (titre du sujet, sans casse) ; `order` (défaut `desc`) ; filtres :

- `topic_id` (entier ≥ 1) : articles de ce sujet ;
- `source_id` (entier ≥ 1) ;
- `date_from`, `date_to` : `AAAA-MM-JJ` strict (une date-heure est refusée), entre 2000 et 2100, `date_from` ≤ `date_to`, sinon `422`. Filtre sur **`published_at`**, en **UTC** : `date_from` inclus (00:00 UTC), `date_to` inclus **jour entier** (jusqu'au lendemain 00:00 UTC exclu). **Un article sans date de publication est exclu dès qu’une borne est donnée** (`published_at` nul ne satisfait aucune comparaison) (il apparaît sans filtre de date, en dernier du tri par date) ;
- `ungrouped=true` : `topic_id IS NULL` (`false` = pas de filtre). **Incompatible avec `topic_id` → `422`** `« ungrouped » et « topic_id » s'excluent`.

Les filtres se combinent (ET). Item :

```json
{ "id": 12, "title": "…", "url": "https://…", "published_at": "2026-11-03T10:00:00Z", "fetched_at": "2026-11-03T10:05:00Z",
  "source": { "id": 3, "name": "Le Monde", "active": true },
  "topic": { "id": 7, "title": "Retraites" }, "grouped": true }
```

`topic: null` et `grouped: false` pour un article non regroupé. Une source désactivée reste listée (`source.active: false`). Deux requêtes SQL quelle que soit la taille de page (la page avec ses jointures sur la source et le sujet, et un `COUNT`).

#### `GET /api/admin/topics`

Paramètres : `page`, `page_size`, `sort` = `approvals` (défaut) | `title` | `articles` | `updated` ; `order` (défaut `desc`). Item :

```json
{ "id": 7, "title": "Retraites", "article_count": 5, "source_count": 3, "updated_at": "2026-11-26T09:30:00Z", "approvals": 12, "image_url": "https://…" }
```

`source_count` : médias distincts. `image_url` : image du plus récent article qui en a une (comme les cartes citoyennes), ou `null`. Agrégats calculés par le SQL de la page (deux requêtes avec le `COUNT`). Plus de `state`, `wave`, `vote_count` ni de filtre `state` (V1). `approvals` : nombre de comptes ayant le sujet dans leur une de l'**édition en cours** (`edition_state`, y compris une édition échue non encore publiée), 0 sans approbation ; tous les sujets sont listés (pas seulement le bassin). Tri par `approvals` : mêmes règles d'ordre total (`id` en départage).

#### `GET /api/admin/topics/{id}`

`404 {"detail": "Sujet introuvable."}` si inconnu. Sinon :

```json
{
  "id": 7, "title": "…", "summary": "…",
  "first_seen_at": "…", "updated_at": "…",
  "article_count": 5, "source_count": 3,
  "articles": [ { "id": 1, "title": "…", "url": "…", "source": { "id": 3, "name": "…", "active": true }, "published_at": "…|null" } ],
  "articles_truncated": false,
  "approvals": 12,
  "history": [ { "edition_date": "2026-11-26", "rank": 3, "approvals": 40, "proportion": 0.333 } ]
}
```

- **Articles** : du plus récent au plus ancien (`published_at`, sans date en dernier, puis `id`), 200 au plus ; `articles_truncated` signale la coupe (`article_count` reste le vrai nombre).
- **`approvals`** : approbations courantes (édition en cours). **`history`** : les éditions **publiées** où le sujet figure ou a été retenu par des comptes, les plus récentes d'abord, 30 au plus ; `rank` est `null` quand il avait des approbations sans entrer dans la une (alors `approvals` et `proportion` viennent des sélections de ce jour, sur les participants figés) ; sinon chiffres figés de l'édition. Calculé en SQL agrégé.

### Éditions et aperçu (implémenté)

| Route | Réponse |
|---|---|
| `GET /api/admin/edition/preview` | `{ "computed_at", "edition_date", "participants", "topics": [ItemAdmin ×≤10], "next": [ItemAdmin rangs 11–20], "ties": [{"approvals": 12, "topic_ids": [3, 9], "broken_by": "source_count\|updated_at\|id", "crosses_cut": true}] }`. Ne publie rien, ne fige rien, n'écrit rien : elle appelle exactement `aggregate` (celle de `close_due_edition`), pour `edition_date` = l'édition ciblée par le calendrier (`edition_state`) à l'heure du serveur ; des tests prouvent le même classement que la clôture, l'absence d'écriture et un nombre constant de requêtes. `proportion` arrondie à 3 décimales. |
| `GET /api/admin/editions` | `{ "items": [{date, published_at, participants, topic_count}], "total", "page", "page_size" }`, plus récentes d'abord, pagination `page`/`page_size` comme les autres listes. |
| `GET /api/admin/editions/{date}` | l'édition complète (même forme que `GET /api/editions/{date}` : approbations et proportion) · `404 {"detail": "Édition introuvable."}` · `422` si la date est mal formée. |

`ItemAdmin` (`tied_with` : les autres sujets du même score ; `broken_by` : critère le plus profond ayant servi à départager son groupe, `null` s'il est seul) : `{ "rank", "topic_id", "title", "approvals", "proportion", "source_count", "article_count", "updated_at", "tied_with": [ids], "broken_by": null | "source_count" | "updated_at" | "id", "image_url": null | "https://…" }` (`image_url` : l'image du sujet, en lien direct, comme dans les cartes). Jamais d'e-mail dans les réponses admin hors `/api/admin/feedback`.

## Santé (implémenté)

### `GET /api/health`

- `200` → `{"status": "ok"}` si la base répond.
- `503` → `{"detail": "Base de données indisponible"}`.

## Avis (admin) — `/api/admin/feedback`

Derrière la session admin (`401` sinon, y compris avec une session citoyenne). **Seules routes admin qui renvoient une adresse e-mail** (celle de l'avis). Les avis sont ceux de `POST /api/feedback`.

| Route | Rôle |
|---|---|
| `GET /api/admin/feedback?unread_only=false&page=1&page_size=50` | Liste du plus récent au plus ancien : `{ "items": [Avis], "total", "unread_count", "page", "page_size" }` ; `unread_only=true` ne garde que les non lus (`total` en tient compte, `unread_count` non). `Avis` : `{ "id", "created_at", "kind": "problem"\|"idea"\|"other", "email", "page_name", "page_url", "excerpt" (début du message, 140 caractères au plus), "is_read", "answered" }`. `answered` : au moins une réponse a été envoyée. |
| `GET /api/admin/feedback/unread-count` | `{ "unread_count" }` : le nombre affiché à côté de l'onglet. |
| `GET /api/admin/feedback/{id}` | Détail, sans effet de bord : les champs de `Avis` sauf `excerpt`, plus `message` (complet), `screen`, `browser`, `recent_actions` (liste de 20 actions au plus, `null` si le visiteur ne l'a pas jointe) et `replies` (`[{ "id", "created_at", "message" }]`, de la plus ancienne à la plus récente). `404` si inconnu. |
| `POST /api/admin/feedback/{id}/read` · `…/unread` | Marque lu / non lu (idempotent) ; répond avec le détail. Le backoffice appelle `read` quand l'admin ouvre un avis. `404` si inconnu. |
| `POST /api/admin/feedback/{id}/replies` | Corps `{ "message" }` (espaces de bord retirés, 1 à 5000 caractères). Envoie l'e-mail à l'adresse de l'avis (objet `Citizen News : réponse à votre avis « début de l'avis, coupé à un mot, 60 caractères au plus… »`, corps : la réponse puis l'avis cité) **puis** enregistre la réponse. `201` + le détail de l'avis (avec `replies`, `answered: true`) · `422` message vide ou trop long (rien envoyé) · `404` avis inconnu · `502 { "detail" }` si l'envoi échoue : rien n'est enregistré, l'avis n'est pas marqué répondu, on peut réessayer. Cas limite accepté : si l'e-mail part et que l'enregistrement échoue ensuite (`500`), la réponse n'apparaît pas et un nouvel essai envoie un **second e-mail** à l'auteur. |
| `DELETE /api/admin/feedback/{id}` | Suppression définitive (l'avis, son parcours et ses réponses, par cascade). `204`, `404` si inconnu. |

Migration `0011` : colonne `feedback.is_read` (faux par défaut) et index sur `created_at`. Migration `0012` : table `feedback_replies` (`id`, `feedback_id` → `feedback` `ON DELETE CASCADE`, `created_at`, `message`). Les réponses de l'utilisateur ne sont pas reçues par l'application.
