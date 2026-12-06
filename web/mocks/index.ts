import { editions } from "./fixtures";

const LATENCY_MS = 150;
const json = (status: number, body?: unknown, headers?: Record<string, string>) =>
  new Response(body === undefined ? null : JSON.stringify(body), {
    status,
    headers: { "Content-Type": "application/json", ...headers },
  });

type Body = { email?: string; token?: string; topic_ids?: number[]; publication?: boolean; reminder_hour?: number | null } | undefined;

const CLOSES = () => new Date(Date.now() + 2 * 3_600_000).toISOString();
/** Thèmes de l'API (config/themes.yaml), dans l'ordre d'affichage. */
const THEMES = [
  { key: "politique", label: "Politique" },
  { key: "international", label: "International" },
  { key: "economie", label: "Économie" },
  { key: "societe", label: "Société" },
  { key: "environnement", label: "Environnement" },
  { key: "sciences", label: "Sciences et tech" },
  { key: "culture", label: "Culture" },
  { key: "sport", label: "Sport" },
];
// Un thème par sujet fictif, sauf le dernier (pas encore classé) ; « International » reste vide.
const MOCK_THEMES = ["politique", "societe", "economie", "sport", "politique", "culture", "societe", "environnement", "sciences", "societe", "economie", "sport", "culture", null];

const topicCards = Array.from({ length: 14 }, (_, i) => ({
  id: i + 1,
  title: `Sujet de démonstration n° ${i + 1}`,
  summary: `Résumé court et factuel du sujet n° ${i + 1}.`,
  sources: [
    { name: "Le Monde", url: "https://example.org/a", title: `Article A${i + 1}`, published_at: new Date(Date.now() - i * 3_600_000).toISOString() },
    { name: "Ouest-France", url: "https://example.org/b", title: `Article B${i + 1}`, published_at: new Date(Date.now() - i * 3_000_000).toISOString() },
  ],
  article_count: 2 + (i % 5),
  source_count: 2 + (i % 4),
  first_seen_at: new Date(Date.now() - (i + 3) * 3_600_000).toISOString(),
  updated_at: new Date(Date.now() - i * 1_800_000).toISOString(),
  image_url: null,
  theme: MOCK_THEMES[i],
}));

const themeCounts = () =>
  THEMES.map((t) => ({ ...t, count: topicCards.filter((c) => c.theme === t.key).length })).filter((t) => t.count > 0);

/**
 * Simule l'API en interceptant fetch pour les URL /api/*.
 * État en mémoire (session) : remis à zéro au rechargement.
 */
export function installMocks() {
  const realFetch = window.fetch.bind(window);
  let session: string | null = null;
  let uneIds: number[] = [];
  let uneAddedAt: string | null = null;
  const uneBody = () => ({
    edition_date: new Date().toISOString().slice(0, 10),
    closes_at: CLOSES(),
    open: true,
    topic_ids: uneIds,
    last_added_at: uneIds.length ? uneAddedAt : null,
  });

  async function handle(method: string, url: URL, body: Body): Promise<Response> {
    const path = url.pathname.replace(/^\/api/, "");
    const route = `${method} ${path}`;

    const detail = /^GET \/admin\/editions\/(\d{4}-\d{2}-\d{2})$/.exec(route);
    if (detail) {
      const found = editions.find((e) => e.date === detail[1]);
      return found ? json(200, found) : json(404, { detail: "Édition introuvable." });
    }

    const articlesOf = /^GET \/topics\/(\d+)\/articles$/.exec(route);
    if (articlesOf) {
      // Tous les articles du sujet : les sources figées, chacune déclinée en deux articles du même média.
      const id = Number(articlesOf[1]);
      const t = editions.flatMap((e) => e.topics).find((x) => x.topic_id === id);
      if (!t) return json(404, { detail: "Sujet introuvable." });
      const articles = t.sources.flatMap((src, i) => [
        src,
        { ...src, url: `${src.url}#suite`, title: `${src.title} (suite)`, published_at: new Date(Date.now() - (i + 5) * 3_600_000).toISOString() },
      ]);
      return json(200, { topic_id: id, articles });
    }

    switch (route) {
      // Notifications : clé publique de démonstration (celle de l'exemple de la RFC 8291) ; rien n'est envoyé.
      case "GET /push/config":
        return json(200, {
          enabled: true,
          public_key: "BCVxsr7N_eNgVRqvHtD0zTZsEc6-VV-JvLexhqUzORcxaOzi6-AYWXvTBHm4bjyPjs7Vd8pZGH6SRpkNtoIAiw4",
          reminder_hours: [9, 12, 16],
        });
      case "PUT /push/subscription":
        return json(200, { publication: Boolean(body?.publication), reminder_hour: body?.reminder_hour ?? null });
      case "DELETE /push/subscription":
        return json(204);
      case "GET /admin/me":
        return json(200, { authenticated: true });
      case "GET /admin/edition/preview": {
        const item = (rank: number, over: Record<string, unknown> = {}) => ({
          rank, topic_id: rank, title: `Sujet de démonstration n° ${rank}`, approvals: 60 - rank * 3, proportion: (60 - rank * 3) / 100,
          source_count: 2 + (rank % 4), article_count: 4 + rank, updated_at: new Date(Date.now() - rank * 1_800_000).toISOString(),
          tied_with: [] as number[], broken_by: null as string | null, ...over,
        });
        if (new URLSearchParams(window.location.search).get("mock") === "vide") {
          return json(200, { computed_at: new Date().toISOString(), edition_date: new Date().toISOString().slice(0, 10), participants: 0, ai_participants: 0, topics: [], next: [], ties: [] });
        }
        const topics = Array.from({ length: 10 }, (_, i) => item(i + 1));
        topics[9] = item(10, { approvals: 30, proportion: 0.3, tied_with: [11], broken_by: "updated_at" });
        const next = Array.from({ length: 10 }, (_, i) => item(i + 11));
        next[0] = item(11, { approvals: 30, proportion: 0.3, tied_with: [10], broken_by: "updated_at" });
        return json(200, {
          computed_at: new Date().toISOString(), edition_date: new Date().toISOString().slice(0, 10), participants: 100, ai_participants: 16, topics, next,
          ties: [{ approvals: 30, topic_ids: [10, 11], broken_by: "updated_at", crosses_cut: true }],
        });
      }
      case "GET /admin/editions": {
        const empty = new URLSearchParams(window.location.search).get("mock") === "vide";
        const all = empty ? [] : editions;
        const pageSize = Number(url.searchParams.get("page_size") ?? 50);
        const page = Number(url.searchParams.get("page") ?? 1);
        return json(200, {
          items: all.slice((page - 1) * pageSize, page * pageSize).map((e) => ({
            date: e.date, published_at: e.published_at, participants: e.participants, ai_participants: e.ai_participants, topic_count: e.topics.length,
          })),
          total: all.length, page, page_size: pageSize,
        });
      }
      case "GET /ia": {
        const names = ["Les Multiculturalistes", "Les Centristes", "Les Identitaires"];
        return json(200, {
          source: { name: "Cluster17", url: "https://cluster17.com/les-clusters/" },
          edition_date: editions[0].date,
          current_edition_date: new Date().toISOString().slice(0, 10),
          users: names.map((name, i) => ({
            key: `cluster-0${i + 1}`, cluster: i + 1, name,
            display_name: `Utilisateur IA · Cluster ${i + 1} « ${name} » (inspiré par Cluster17)`,
            share: 7, url: "https://cluster17.com/les-clusters/", portrait: `Portrait fictif du profil « ${name} ».`,
            picks: editions[0].topics.slice(0, 2 + i % 2).map((t) => ({ topic_id: t.topic_id, title: t.title, reason: "Raison fictive.", rank: t.rank })),
            composed_today: i !== 2,
          })),
        });
      }
      case "GET /edition/current": {
        // Fermeture dans 2 h : le compte à rebours bouge sous les yeux. ?mock=vide : aucune édition publiée ;
        // ?mock=soir : le soir (la une publiée en avant, journée suivante dans 6 h).
        const mode = new URLSearchParams(window.location.search).get("mock");
        const evening = mode === "soir";
        const close = Date.now() + (evening ? 19 : 2) * 3_600_000;
        return json(200, {
          edition: mode === "vide" ? null : editions[0],
          next_close_at: new Date(close).toISOString(),
          server_time: new Date().toISOString(),
          day_starts_at: new Date(close - 13 * 3_600_000).toISOString(),
          composers: evening ? null : 412,
        });
      }
      case "GET /editions": {
        const limit = Number(url.searchParams.get("limit") ?? 30);
        return json(200, {
          items: editions.slice(0, limit).map((e) => ({
            date: e.date,
            published_at: e.published_at,
            participants: e.participants,
            ai_participants: e.ai_participants,
            topic_count: e.topics.length,
          })),
        });
      }
      case "POST /auth/magic-link":
        if (!body?.email || !String(body.email).includes("@")) return json(422, { detail: "Adresse e-mail invalide." });
        // Pour rejouer le cas « trop de demandes » : limite@example.org
        if (body.email === "limite@example.org") return json(429, { detail: "Trop de demandes." }, { "Retry-After": "5" });
        // Toujours 202, que le compte existe ou non. Lien de test : /connexion?token=demo
        return json(202);
      case "POST /auth/verify":
        // Jeton à usage unique : tout jeton non vide est accepté, sauf « expire » (rejoue le cas 400).
        if (!body?.token || body.token === "expire") return json(400, { detail: "Lien invalide ou expiré." });
        session = "demo@example.org";
        uneIds = [];
        return json(200, { email: session });
      case "POST /auth/logout":
        session = null;
        uneIds = [];
        return json(204);
      case "GET /topics/pool": {
        const tab = url.searchParams.get("tab") ?? "random";
        let items = [...topicCards];
        if (tab === "random") {
          const seed = url.searchParams.get("seed") ?? "";
          if (seed.length < 8) return json(422, { detail: "Graine invalide." });
          const h = (id: number) => [...`${seed}:${id}`].reduce((a, c) => (a * 31 + c.charCodeAt(0)) >>> 0, 7);
          items.sort((a, b) => h(a.id) - h(b.id));
        } else if (tab === "theme") {
          const theme = url.searchParams.get("theme");
          if (theme !== null && !THEMES.some((t) => t.key === theme)) return json(422, { detail: "Thème inconnu." });
          items = items.filter((t) => t.theme !== null && (theme === null || t.theme === theme));
        } else if (tab !== "recent") return json(422, { detail: "Onglet inconnu." });
        if (tab !== "random") items.sort((a, b) => b.updated_at.localeCompare(a.updated_at));
        return json(200, { edition_date: uneBody().edition_date, closes_at: CLOSES(), open: true, total: items.length, items, themes: themeCounts() });
      }
      case "GET /me/une":
        return session ? json(200, uneBody()) : json(401, { detail: "Non connecté." });
      case "POST /me/une/merge": {
        if (!session) return json(401, { detail: "Non connecté." });
        const before = uneIds.length;
        for (const id of body?.topic_ids ?? []) if (uneIds.length < 10 && !uneIds.includes(id) && id <= 14) uneIds.push(id);
        const added = uneIds.length - before;
        if (added > 0) uneAddedAt = new Date().toISOString();
        return json(200, { added, ignored: (body?.topic_ids?.length ?? 0) - added, une: uneBody() });
      }
      case "GET /me":
        return session ? json(200, { email: session }) : json(401, { detail: "Non connecté." });
      case "PUT /me/une": {
        if (!session) return json(401, { detail: "Non connecté." });
        uneIds = [...new Set<number>(body?.topic_ids ?? [])].slice(0, 10);
        uneAddedAt = new Date().toISOString();
        return json(200, uneBody());
      }
      case "GET /me/unes": {
        // Mes unes passées : les sujets 1 à 3 de chaque édition fictive, le premier entré dans la une citoyenne.
        if (!session) return json(401, { detail: "Non connecté." });
        const items = editions.map((e) => ({
          edition_date: e.date,
          published: true,
          participants: e.participants,
          topics: [
            { topic_id: e.topics[0].topic_id ?? 1, title: e.topics[0].title, rank: e.topics[0].rank },
            { topic_id: 9001, title: "Un sujet resté hors de la une citoyenne", rank: null },
          ],
        }));
        return json(200, { items, next_before: null });
      }
      default: {
        const m = /^GET \/editions\/(\d{4}-\d{2}-\d{2})$/.exec(route);
        const t = /^(PUT|DELETE) \/me\/une\/topics\/(\d+)$/.exec(route);
        if (t) {
          if (!session) return json(401, { detail: "Non connecté." });
          const id = Number(t[2]);
          if (t[1] === "DELETE") uneIds = uneIds.filter((x) => x !== id);
          else if (!uneIds.includes(id)) {
            if (uneIds.length >= 10) return json(409, { detail: "Votre une est complète" });
            uneIds.push(id);
            uneAddedAt = new Date().toISOString();
          }
          return json(200, uneBody());
        }
        const found = m && editions.find((e) => e.date === m[1]);
        if (found) return json(200, found);
        if (m) return json(404, { detail: "Édition introuvable." });
        return json(404, { detail: "Introuvable." });
      }
    }
  }

  window.fetch = async (input, init) => {
    const raw = typeof input === "string" ? input : input instanceof URL ? input.href : input.url;
    const url = new URL(raw, window.location.origin);
    if (!url.pathname.startsWith("/api/")) return realFetch(input, init);
    await new Promise((r) => setTimeout(r, LATENCY_MS));
    const body = typeof init?.body === "string" ? JSON.parse(init.body) : undefined;
    return handle((init?.method ?? "GET").toUpperCase(), url, body);
  };

  console.info("[mocks] API simulée active (VITE_USE_MOCKS=true)");
}
