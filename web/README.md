# Citizen News — front (`web/`)

React + Vite + TypeScript, React Router, TanStack Query, CSS modules. Interface en français, mobile d'abord.

## Commandes

```sh
npm install
npm run dev      # http://localhost:5173, API simulée par défaut
npm run lint
npm test
npm run build    # sortie statique dans dist/
```

## API réelle ou simulée

| `VITE_USE_MOCKS` | Comportement |
|---|---|
| `true` (défaut en `npm run dev`) | `web/mocks/` intercepte `fetch` sur `/api/*` (état en mémoire, sujets fictifs). Rien n'est inclus dans le build de production. |
| `false` (défaut en build) | Le proxy de Vite redirige `/api` vers `VITE_API_URL` (défaut `http://localhost:8000`). |

Exemple : `VITE_USE_MOCKS=false VITE_API_URL=http://localhost:8000 npm run dev`. Voir `.env.example`.

Dans le mock, toute `POST /api/auth/verify` avec un token non vide ouvre une session (`demo@example.org`). L'accueil est en « journée » par défaut ; `/?mock=soir` montre le soir (la une publiée en avant), `/?mock=vide` l'absence d'édition.

## Structure

- `src/api/` — client typé (`client.ts`, `ApiError` avec `status`, `isUnauthorized`, `isRateLimited`, `retryAfter`), types du contrat, hooks TanStack Query.
- `src/components/` — `Layout` (en-tête compact : logo, icône de compte, menu sandwich `SiteMenu` ; onglets La Une · Composer · Comment ça marche ; barre fixe de la journée sur téléphone), `EditionView` (la une façon journal : manchette, sujet n° 1 en grand, miniatures avec chapeau), `AccountButton`.
- `src/lib/cycle.ts` — les deux temps de l'accueil : la journée (`day_starts_at`, 4 h, jusqu'à la clôture de 17 h) pousse la composition ; le soir met la une publiée en avant. La composition reste ouverte tout le temps.
- `src/lib/push.ts`, `src/components/Notifications.tsx`, `public/sw.js` — notifications Web Push : permission, abonnement du navigateur, préférences (parution de la une, rappel à 9, 12 ou 16 h) ; le service worker ne fait qu'afficher les notifications (aucun cache). Sur iPhone, seulement depuis l'écran d'accueil (`manifest.webmanifest`, iOS 16.4+). Ouvert depuis le menu, la ligne de rappel de la journée et « Être prévenu à 17 h » le soir.
- `src/pages/TopicPage.tsx` — page d'un sujet de la une (`/une/AAAA-MM-JJ/rang`) : tout ce que l'édition sait du sujet et tous ses articles (`GET /api/topics/{id}/articles`).
- `src/pages/` — pages provisoires (titre + emplacement), chargées à la demande sauf la home.
- `mocks/` — API simulée.

## Docker

`web/Dockerfile` construit le site statique et le sert avec nginx (port 80) ; `nginx.conf` proxifie `/api/` vers `http://api:8000` et gère le repli SPA. Le jeton du lien magique est dans l'URL : nginx envoie `Referrer-Policy: no-referrer` et journalise `$uri` (sans query string) ; un proxy placé devant doit faire de même.

```sh
docker build -t citizen-news-web web
```

Snippet à ajouter à `docker-compose.yml` (le service `api` doit exister sous ce nom) :

```yaml
  web:
    build: ./web
    depends_on:
      - api
    ports:
      - "8080:80"
```
