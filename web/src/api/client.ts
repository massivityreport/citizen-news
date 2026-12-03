import type {
  AdminArticle,
  AdminFeedbackDetail,
  AdminFeedbackPage,
  AdminSource,
  AdminPool,
  AdminPreview,
  AdminStats,
  AdminTopicDetail,
  AdminTopicRow,
  AiUsers,
  ArchivedUnePage,
  CurrentEdition,
  PushConfig,
  PushPreferences,
  TopicArticles,
  Edition,
  EditionSummary,
  FeedbackInput,
  MergeResult,
  Me,
  Page,
  Pool,
  PoolTab,
  Une,
  VerifyResult,
} from "./types";

const BASE = "/api";

export class ApiError extends Error {
  readonly status: number;
  readonly retryAfter?: number;

  constructor(status: number, message: string, retryAfter?: number) {
    super(message);
    this.name = "ApiError";
    this.status = status;
    this.retryAfter = retryAfter;
  }

  get isUnauthorized() {
    return this.status === 401;
  }

  get isRateLimited() {
    return this.status === 429;
  }
}

const DEFAULT_MESSAGES: Record<number, string> = {
  401: "Vous devez être connecté.",
  429: "Trop de requêtes, réessayez dans un instant.",
};

type UnauthorizedListener = () => void;
const adminUnauthorizedListeners = new Set<UnauthorizedListener>();

/** Appelé quand une route admin (hors connexion et /me) répond 401 : la session a disparu ou expiré. */
export function onAdminUnauthorized(listener: UnauthorizedListener): () => void {
  adminUnauthorizedListeners.add(listener);
  return () => void adminUnauthorizedListeners.delete(listener);
}

const ADMIN_PUBLIC_PATHS = ["/admin/login", "/admin/me"];

export async function request<T>(path: string, init: { method?: string; body?: unknown } = {}): Promise<T> {
  const headers: Record<string, string> = { Accept: "application/json" };
  if (init.body !== undefined) headers["Content-Type"] = "application/json";

  const res = await fetch(`${BASE}${path}`, {
    method: init.method ?? "GET",
    credentials: "include",
    headers,
    body: init.body === undefined ? undefined : JSON.stringify(init.body),
  });

  const text = await res.text();
  let data: unknown;
  if (text) {
    try {
      data = JSON.parse(text);
    } catch {
      data = undefined;
    }
  }

  if (!res.ok) {
    if (res.status === 401 && path.startsWith("/admin/") && !ADMIN_PUBLIC_PATHS.includes(path)) {
      adminUnauthorizedListeners.forEach((listener) => listener());
    }
    const detail = (data as { detail?: unknown } | undefined)?.detail;
    const retry = Number(res.headers.get("Retry-After"));
    throw new ApiError(
      res.status,
      typeof detail === "string" ? detail : (DEFAULT_MESSAGES[res.status] ?? "Une erreur est survenue."),
      Number.isFinite(retry) && retry > 0 ? retry : undefined,
    );
  }
  return data as T;
}

function query(params: Record<string, string>): string {
  const q = new URLSearchParams();
  for (const [k, v] of Object.entries(params)) if (v !== "") q.set(k, v);
  const s = q.toString();
  return s ? `?${s}` : "";
}

export const api = {
  currentEdition: () => request<CurrentEdition>("/edition/current"),

  edition: (date: string) => request<Edition>(`/editions/${encodeURIComponent(date)}`),

  editions: (limit = 30) => request<{ items: EditionSummary[] }>(`/editions?limit=${limit}`),

  aiUsers: () => request<AiUsers>("/ia"),

  pushConfig: () => request<PushConfig>("/push/config"),
  pushSubscribe: (body: { endpoint: string; keys: { p256dh: string; auth: string } } & PushPreferences) =>
    request<PushPreferences>("/push/subscription", { method: "PUT", body }),
  pushUnsubscribe: (endpoint: string) => request<void>("/push/subscription", { method: "DELETE", body: { endpoint } }),
  topicArticles: (id: number) => request<TopicArticles>(`/topics/${id}/articles`),
  pool: (tab: PoolTab, seed?: string) => request<Pool>(`/topics/pool${query({ tab, seed: seed ?? "" })}`),

  une: () => request<Une>("/me/une"),

  uneAdd: (id: number) => request<Une>(`/me/une/topics/${id}`, { method: "PUT" }),

  uneRemove: (id: number) => request<Une>(`/me/une/topics/${id}`, { method: "DELETE" }),

  uneReplace: (topicIds: number[]) => request<Une>("/me/une", { method: "PUT", body: { topic_ids: topicIds } }),

  myUnes: (limit = 20, before?: string) => request<ArchivedUnePage>(`/me/unes${query({ limit: String(limit), before: before ?? "" })}`),

  uneMerge: (topicIds: number[]) =>
    request<MergeResult>("/me/une/merge", { method: "POST", body: { topic_ids: topicIds } }),

  magicLink: (email: string, draft?: { topic_ids: number[] }) =>
    request<void>("/auth/magic-link", { method: "POST", body: draft ? { email, draft } : { email } }),

  verify: (token: string) => request<VerifyResult>("/auth/verify", { method: "POST", body: { token } }),

  feedback: (body: FeedbackInput) => request<void>("/feedback", { method: "POST", body }),

  logout: () => request<void>("/auth/logout", { method: "POST" }),

  /** Renvoie null si pas de session (401). */
  me: async (): Promise<Me | null> => {
    try {
      return await request<Me>("/me");
    } catch (e) {
      if (e instanceof ApiError && e.isUnauthorized) return null;
      throw e;
    }
  },

  adminLogin: (password: string) =>
    request<{ authenticated: true }>("/admin/login", { method: "POST", body: { password } }),

  adminLogout: () => request<void>("/admin/logout", { method: "POST" }),

  /** true si la session admin est valide, false sinon (401). */
  adminMe: async (): Promise<boolean> => {
    try {
      await request<{ authenticated: true }>("/admin/me");
      return true;
    } catch (e) {
      if (e instanceof ApiError && e.isUnauthorized) return false;
      throw e;
    }
  },

  adminSources: () => request<AdminSource[]>("/admin/sources"),

  adminAddSource: (source: { name: string; feed_url: string }) =>
    request<AdminSource>("/admin/sources", { method: "POST", body: source }),

  adminSetSourceActive: (id: number, active: boolean) =>
    request<AdminSource>(`/admin/sources/${id}/${active ? "reactivate" : "deactivate"}`, { method: "POST" }),

  /** `confirm` : nombre d’articles qui seront supprimés (le serveur refuse s’il a changé). */
  adminDeleteSource: (id: number, confirm: number) =>
    request<{ id: number; deleted_articles: number }>(`/admin/sources/${id}?confirm=${confirm}`, { method: "DELETE" }),

  /** Les paramètres vides sont omis. */
  adminArticles: (params: Record<string, string>) => request<Page<AdminArticle>>(`/admin/articles${query(params)}`),

  adminTopics: (params: Record<string, string>) => request<Page<AdminTopicRow>>(`/admin/topics${query(params)}`),

  adminStats: () => request<AdminStats>("/admin/stats"),

  adminPool: () => request<AdminPool>("/admin/pool"),

  adminTopic: (id: number) => request<AdminTopicDetail>(`/admin/topics/${id}`),

  /** Paginée comme les autres listes admin (page, page_size). */
  adminEditions: (params: Record<string, string>) => request<Page<EditionSummary>>(`/admin/editions${query(params)}`),

  adminEdition: (date: string) => request<Edition>(`/admin/editions/${encodeURIComponent(date)}`),

  adminFeedback: (params: Record<string, string>) => request<AdminFeedbackPage>(`/admin/feedback${query(params)}`),

  adminFeedbackUnread: () => request<{ unread_count: number }>("/admin/feedback/unread-count"),

  adminFeedbackItem: (id: number) => request<AdminFeedbackDetail>(`/admin/feedback/${id}`),

  adminFeedbackSetRead: (id: number, read: boolean) =>
    request<AdminFeedbackDetail>(`/admin/feedback/${id}/${read ? "read" : "unread"}`, { method: "POST" }),

  adminFeedbackReply: (id: number, message: string) =>
    request<AdminFeedbackDetail>(`/admin/feedback/${id}/replies`, { method: "POST", body: { message } }),

  adminFeedbackDelete: (id: number) => request<void>(`/admin/feedback/${id}`, { method: "DELETE" }),

  adminPreview: () => request<AdminPreview>("/admin/edition/preview"),
};
