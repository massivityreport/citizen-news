export interface Source {
  name: string;
  url: string;
  title: string;
  /** null : l'article du flux n'a pas de date. */
  published_at: string | null;
}

/** Sujet du bassin (contrat V2) : aucun compteur d'approbation avant la publication. */
export interface TopicCard {
  id: number;
  title: string;
  summary: string;
  sources: Source[];
  article_count: number;
  source_count: number;
  first_seen_at: string;
  updated_at: string;
  /** https validée côté serveur, ou null. Chargée en hotlink par le navigateur. */
  image_url: string | null;
  /** Clé du thème (classé par le modèle), ou null tant que le sujet n'est pas classé. */
  theme: string | null;
}

export type PoolTab = "random" | "recent" | "theme";

/** Thème présent dans le bassin du jour, avec son nombre de sujets. */
export interface ThemeCount {
  key: string;
  label: string;
  count: number;
}

/** Bassin du jour (contrat V2). `items` : 300 au plus, sans pagination. */
export interface Pool {
  edition_date: string;
  closes_at: string;
  open: boolean;
  total: number;
  items: TopicCard[];
  /** Thèmes non vides du bassin entier (quel que soit l'onglet), dans l'ordre d'affichage. */
  themes: ThemeCount[];
}

/** Une personnelle de l'édition en cours (sans compteur), contrat V2. */
export interface Une {
  edition_date: string;
  closes_at: string;
  open: boolean;
  topic_ids: number[];
  /** Dernier ajout encore dans la une (null : une vide). Les retraits ne la changent pas. */
  last_added_at?: string | null;
}

/** Brouillon joint au lien de connexion alors que le compte a déjà une une pour cette édition : rien n'a été écrit. */
export interface DraftConflict {
  edition_date: string;
  une_count: number;
  une_last_added_at: string | null;
  /** Sujets du brouillon au bassin et absents de la une. */
  topic_ids: number[];
}

/** Sujet d'une une archivée : `rank` dans la une citoyenne publiée, null s'il n'y est pas entré. */
export interface ArchivedTopic {
  topic_id: number;
  title: string;
  rank: number | null;
}

export interface ArchivedUne {
  edition_date: string;
  /** false : édition close, publication en attente. */
  published: boolean;
  participants: number | null;
  topics: ArchivedTopic[];
}

export interface ArchivedUnePage {
  items: ArchivedUne[];
  next_before: string | null;
}

export interface MergeResult {
  added: number;
  ignored: number;
  une: Une;
}

/** Sujet figé d'une édition publiée. `topic_id` peut être null (sujet supprimé depuis). */
export interface EditionTopic {
  rank: number;
  topic_id: number | null;
  title: string;
  summary: string;
  sources: Source[];
  source_count: number;
  article_count: number;
  approvals: number;
  /** approvals / participants, entre 0 et 1. */
  proportion: number;
  image_url: string | null;
}

export interface Edition {
  /** Date locale AAAA-MM-JJ de la clôture : clé et permalien. */
  date: string;
  published_at: string;
  /** Participants, utilisateurs IA compris. */
  participants: number;
  /** Dont les utilisateurs IA (page /ia). */
  ai_participants: number;
  topics: EditionTopic[];
}

export interface CurrentEdition {
  edition: Edition | null;
  next_close_at: string;
  server_time: string;
  /** Début de la « journée » qui finit à next_close_at (4 h à Paris) : avant, c'est le « soir ». */
  day_starts_at: string;
  /** Citoyens ayant déjà composé une une pour l'édition ouverte ; null sous le seuil d'affichage. */
  composers: number | null;
}

/** Notifications (Web Push) : activées sur ce serveur, clé publique VAPID, heures de rappel possibles. */
export interface PushConfig {
  enabled: boolean;
  public_key: string | null;
  reminder_hours: number[];
}

export interface PushPreferences {
  publication: boolean;
  reminder_hour: number | null;
}

/** Tous les articles d'un sujet, du plus récent au plus ancien. */
export interface TopicArticles {
  topic_id: number;
  articles: Source[];
}

export interface EditionSummary {
  date: string;
  published_at: string;
  participants: number;
  ai_participants: number;
  topic_count: number;
}

export interface Me {
  email: string;
}

export interface VerifyResult extends Me {
  /** Brouillon de une fusionné à la vérification (null : aucun, ou édition fermée). */
  draft: { added: number; ignored: number; conflict?: DraftConflict | null } | null;
}

export interface AdminSource {
  id: number;
  name: string;
  feed_url: string;
  active: boolean;
  article_count: number;
  last_article_at: string | null;
}

export interface Page<T> {
  items: T[];
  total: number;
  page: number;
  page_size: number;
}

export interface AdminSourceRef {
  id: number;
  name: string;
  active: boolean;
}

export interface AdminArticle {
  id: number;
  title: string;
  url: string;
  source: AdminSourceRef;
  published_at: string | null;
  fetched_at: string;
  topic: { id: number; title: string } | null;
  grouped: boolean;
}

/** Ligne de GET /api/admin/topics (contrat V2) : approbations de l'édition en cours. */
export interface AdminTopicRow {
  id: number;
  title: string;
  article_count: number;
  source_count: number;
  updated_at: string;
  approvals: number;
  image_url: string | null;
}

export interface AdminStatsCounts {
  articles: number;
  /** Unes enregistrées. */
  selections: number;
}

export interface AdminStats {
  last_24h: AdminStatsCounts;
  total: AdminStatsCounts;
  /** Sujets dans le bassin en ce moment. */
  pool_now: number;
  /** 30 jours UTC, un point par jour. `pool` : sujets dans le bassin à la clôture de ce jour (null avant la clôture). */
  series: { date: string; articles: number; selections: number; pool: number | null }[];
}

/** Tranches d’âge d’un sujet (depuis son premier article) : < 1 j, 1-2 j, 2-4 j, 4 j et plus. */
export type AgeBucket = "lt_1d" | "d1_2" | "d2_4" | "d4_plus";

/** Suivi du bassin : historiques rejoués avec la règle actuelle, à chaque clôture. */
export interface AdminPool {
  now: string;
  /** Le bassin de l’édition du jour J compte les articles datés depuis J-1 à cette heure (heure locale). */
  start_hour: number;
  min_sources: number;
  current_size: number;
  /** Du plus ancien au plus récent. */
  days: {
    edition_date: string;
    closes_at: string;
    pool: number;
    entered: number;
    stayed: number;
    left: number;
    ages: Record<AgeBucket, number>;
  }[];
  /** Bassin actuel, par tranche d’âge (tranches vides omises). */
  by_age: {
    bucket: AgeBucket;
    topics: number;
    avg_articles: number;
    avg_sources: number;
    avg_window_articles: number;
    avg_window_sources: number;
  }[];
  /** Bassin actuel, les plus anciens d’abord. */
  oldest: {
    id: number;
    title: string;
    first_seen_at: string;
    age_hours: number;
    article_count: number;
    source_count: number;
    window_articles: number;
    window_sources: number;
    days_in_pool: number;
  }[];
  /** Articles de la fenêtre des plus anciens sujets. */
  oldest_articles: { topic_id: number; date: string; media: string; title: string; url: string }[];
}

/** Approbations d'un sujet dans une édition publiée. */
export interface AdminTopicHistory {
  edition_date: string;
  approvals: number;
  proportion: number;
  rank: number | null;
}

export interface AdminTopicDetail {
  id: number;
  title: string;
  summary: string;
  first_seen_at: string;
  updated_at: string;
  article_count: number;
  source_count: number;
  /** Approbations de l'édition en cours. */
  approvals: number;
  /** 30 dernières éditions publiées, la plus récente d'abord. */
  history: AdminTopicHistory[];
  articles: { id: number; title: string; url: string; source: AdminSourceRef; published_at: string | null }[];
  articles_truncated: boolean;
}

export type TieCriterion = "source_count" | "updated_at" | "id";

export interface AdminPreviewItem {
  rank: number;
  topic_id: number;
  title: string;
  approvals: number;
  proportion: number;
  source_count: number;
  article_count: number;
  updated_at: string;
  tied_with: number[];
  broken_by: TieCriterion | null;
  image_url: string | null;
}

export interface AdminPreviewTie {
  approvals: number;
  topic_ids: number[];
  broken_by: TieCriterion;
  /** L'égalité enjambe la coupure entre le 10e et le 11e rang. */
  crosses_cut: boolean;
}

export interface AdminPreview {
  computed_at: string;
  edition_date: string;
  participants: number;
  ai_participants: number;
  topics: AdminPreviewItem[];
  next: AdminPreviewItem[];
  ties: AdminPreviewTie[];
}

export type FeedbackKind = "problem" | "idea" | "other";

/** Corps de POST /api/feedback. `email` n'est envoyé que sans session (le serveur utilise celui de la session sinon). */
export interface FeedbackInput {
  kind: FeedbackKind;
  message: string;
  email?: string;
  page_name: string;
  page_url: string;
  screen: string;
  /** Le parcours récent, seulement si l'utilisateur l'a joint (20 actions au plus). */
  recent_actions?: RecentAction[];
}

/** Une action du parcours récent (joint à l'avis sur demande). `page` : chemin sans paramètres ; `topic_id` : sujets seulement. */
export interface RecentAction {
  type: "page" | "topic_added" | "topic_removed" | "login";
  at: string;
  page?: string;
  topic_id?: number;
}

/** Une ligne de la liste des avis (backoffice). `answered` : au moins une réponse a été envoyée par e-mail. */
export interface AdminFeedbackItem {
  id: number;
  created_at: string;
  kind: FeedbackKind;
  email: string;
  page_name: string;
  page_url: string;
  excerpt: string;
  is_read: boolean;
  answered: boolean;
}

export interface AdminFeedbackPage extends Page<AdminFeedbackItem> {
  unread_count: number;
}

/** Une réponse envoyée par e-mail à l'auteur d'un avis. */
export interface AdminFeedbackReply {
  id: number;
  created_at: string;
  message: string;
}

export interface AdminFeedbackDetail {
  id: number;
  created_at: string;
  kind: FeedbackKind;
  email: string;
  message: string;
  page_name: string;
  page_url: string;
  screen: string;
  browser: string;
  /** Le parcours récent, null si le visiteur ne l'a pas joint. */
  recent_actions: RecentAction[] | null;
  is_read: boolean;
  answered: boolean;
  /** Du plus ancien au plus récent. */
  replies: AdminFeedbackReply[];
}

/** Un choix d'un utilisateur IA pour la dernière édition publiée. */
export interface AiPick {
  topic_id: number;
  title: string;
  reason: string;
  /** Rang dans la une collective publiée, null si le sujet n'y est pas. */
  rank: number | null;
}

export interface AiUser {
  key: string;
  cluster: number;
  /** Nom du cluster, ex. « Les Centristes ». */
  name: string;
  display_name: string;
  /** Part approximative de la population française selon Cluster17 (%). */
  share: number;
  url: string;
  portrait: string;
  picks: AiPick[];
  /** Sa une de l'édition en cours est enregistrée (contenu visible après la clôture). */
  composed_today: boolean;
}

/** GET /api/ia */
export interface AiUsers {
  source: { name: string; url: string };
  /** Dernière édition publiée, dont les choix sont montrés. */
  edition_date: string | null;
  current_edition_date: string;
  users: AiUser[];
}
