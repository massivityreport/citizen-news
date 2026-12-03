import { useSyncExternalStore } from "react";
import { useMe, useMyUnes, useUne } from "../api/hooks";
import type { CurrentEdition, Edition } from "../api/types";
import { draftStore } from "./draftStore";
import { parisDate } from "./format";

/**
 * Cycle de l'accueil :
 * - « day » (de day_starts_at, 4 h à Paris, à la clôture de 17 h) : on pousse la composition ;
 * - « evening » (de la publication à day_starts_at) : on met la une publiée en avant ;
 * - « publishing » : clôture passée, la nouvelle une n'est pas encore arrivée (quelques secondes en général).
 * La composition reste ouverte tout le temps ; seule sa mise en avant change.
 */
export type Phase = "day" | "evening" | "publishing";

export function phaseAt(now: number, data: Pick<CurrentEdition, "next_close_at" | "day_starts_at">): Phase {
  const close = Date.parse(data.next_close_at);
  const dayStart = Date.parse(data.day_starts_at);
  if (now >= close) return "publishing";
  return Number.isNaN(dayStart) || now >= dayStart ? "day" : "evening";
}

/** Horloge partagée, relue toutes les 15 s (et à chaque premier abonné) : de quoi suivre les bascules 4 h / 17 h. */
const TICK_MS = 15_000;
let clockNow = Date.now();
let clockTimer: ReturnType<typeof setInterval> | undefined;
const clockListeners = new Set<() => void>();
const clock = {
  subscribe(listener: () => void) {
    if (clockListeners.size === 0) {
      clockNow = Date.now();
      clockTimer = setInterval(() => {
        clockNow = Date.now();
        clockListeners.forEach((l) => l());
      }, TICK_MS);
    }
    clockListeners.add(listener);
    return () => {
      clockListeners.delete(listener);
      if (clockListeners.size === 0) clearInterval(clockTimer);
    };
  },
  get: () => clockNow,
};

/** Horloge du lecteur corrigée de son décalage avec le serveur (`serverTime` relevé à `receivedAt`). */
export function useServerNow(serverTime: string | undefined, receivedAt: number): number {
  const now = useSyncExternalStore(clock.subscribe, clock.get);
  const offset = serverTime ? Date.parse(serverTime) - receivedAt : 0;
  return now + (Number.isFinite(offset) ? offset : 0);
}

/** Phase courante (null tant que l'état de l'édition n'est pas chargé). */
export function usePhase(data: CurrentEdition | undefined, receivedAt: number): Phase | null {
  const now = useServerNow(data?.server_time, receivedAt);
  return data ? phaseAt(now, data) : null;
}

/**
 * Nombre de sujets de MA une en cours (badge « 3/10 », jauge) : celle du compte connecté, sinon le brouillon
 * local de l'édition ouverte. null : inconnu (chargement, édition close en attente de publication).
 * `nextCloseAt` situe l'édition ouverte : un brouillon d'une autre édition ne compte pas.
 */
export function useUneCount(nextCloseAt?: string): number | null {
  const me = useMe();
  const une = useUne(Boolean(me.data));
  const draft = useSyncExternalStore(draftStore.subscribe, draftStore.get);
  if (me.isPending) return null;
  if (me.data) return une.data ? (une.data.open ? une.data.topic_ids.length : null) : null;
  const open = nextCloseAt ? parisDate(nextCloseAt) : null;
  if (draft.editionDate !== null && open && draft.editionDate !== open) return 0;
  return draft.ids.length;
}

export interface MyScore {
  /** Mes sujets entrés dans la une citoyenne. */
  inUne: number;
  /** Taille de ma une pour cette édition. */
  total: number;
  /** topic_id de mes sujets (pour les marquer dans la une). */
  mine: ReadonlySet<number>;
}

/** Mon retour personnel sur une édition publiée (connecté·e et ayant composé pour cette édition), sinon null. */
export function useMyScore(edition: Edition | null | undefined): MyScore | null {
  const me = useMe();
  const unes = useMyUnes(Boolean(me.data && edition));
  if (!me.data || !edition) return null;
  const mine = unes.data?.pages[0]?.items.find((u) => u.edition_date === edition.date && u.published);
  if (!mine || mine.topics.length === 0) return null;
  return {
    inUne: mine.topics.filter((t) => t.rank !== null).length,
    total: mine.topics.length,
    mine: new Set(mine.topics.map((t) => t.topic_id)),
  };
}
