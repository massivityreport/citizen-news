import { api } from "../api/client";
import type { PushPreferences } from "../api/types";

/**
 * Notifications (Web Push), côté navigateur. Le service worker (/sw.js) affiche ce que le serveur envoie ; ici on
 * demande la permission, on abonne le navigateur et on enregistre ses préférences (parution de la une, rappel).
 * Les préférences enregistrées sont aussi gardées en local (localStorage) pour l'affichage : la vérité est
 * l'abonnement du navigateur (relu au démarrage, voir `syncPush`).
 */

export type PushSupport =
  | "supported"
  | "unsupported" // navigateur sans Web Push
  | "ios-install" // iPhone / iPad : seulement depuis l'écran d'accueil (iOS 16.4+)
  | "denied"; // refusé dans le navigateur : à rétablir dans ses réglages

const KEY = "cn.push";

function isIos(): boolean {
  const ua = navigator.userAgent;
  return /iPad|iPhone|iPod/.test(ua) || (/Macintosh/.test(ua) && navigator.maxTouchPoints > 1);
}

function isStandalone(): boolean {
  return window.matchMedia?.("(display-mode: standalone)").matches || (navigator as Navigator & { standalone?: boolean }).standalone === true;
}

export function pushSupport(): PushSupport {
  const capable = "serviceWorker" in navigator && "PushManager" in window && "Notification" in window;
  if (!capable) return isIos() && !isStandalone() ? "ios-install" : "unsupported";
  if (Notification.permission === "denied") return "denied";
  return "supported";
}

// --- Préférences affichées (store partagé, comme le brouillon) ------------------------------------------------------

function read(): PushPreferences | null {
  try {
    const raw = window.localStorage.getItem(KEY);
    if (!raw) return null;
    const v = JSON.parse(raw) as PushPreferences;
    return typeof v.publication === "boolean" ? { publication: v.publication, reminder_hour: v.reminder_hour ?? null } : null;
  } catch {
    return null;
  }
}

let state: PushPreferences | null = read();
const listeners = new Set<() => void>();

export const pushStore = {
  get: () => state,
  subscribe(listener: () => void) {
    listeners.add(listener);
    return () => void listeners.delete(listener);
  },
  set(next: PushPreferences | null) {
    state = next;
    try {
      if (next) window.localStorage.setItem(KEY, JSON.stringify(next));
      else window.localStorage.removeItem(KEY);
    } catch {
      /* stockage indisponible : l'état reste en mémoire pour la visite */
    }
    listeners.forEach((l) => l());
  },
  /** Pour les tests : relit le stockage. */
  reload() {
    state = read();
    listeners.forEach((l) => l());
  },
};

// --- Abonnement -----------------------------------------------------------------------------------------------------

function keyBytes(base64url: string): Uint8Array<ArrayBuffer> {
  const b64 = (base64url + "=".repeat((4 - (base64url.length % 4)) % 4)).replace(/-/g, "+").replace(/_/g, "/");
  const raw = atob(b64);
  const out = new Uint8Array(new ArrayBuffer(raw.length));
  for (let i = 0; i < raw.length; i++) out[i] = raw.charCodeAt(i);
  return out;
}

async function registration(): Promise<ServiceWorkerRegistration> {
  await navigator.serviceWorker.register("/sw.js");
  return navigator.serviceWorker.ready;
}

async function existing(): Promise<PushSubscription | null> {
  if (!("serviceWorker" in navigator)) return null;
  const reg = await navigator.serviceWorker.getRegistration();
  return (await reg?.pushManager.getSubscription()) ?? null;
}

async function save(sub: PushSubscription, prefs: PushPreferences): Promise<PushPreferences> {
  const json = sub.toJSON();
  const saved = await api.pushSubscribe({
    endpoint: sub.endpoint,
    keys: { p256dh: json.keys?.p256dh ?? "", auth: json.keys?.auth ?? "" },
    ...prefs,
  });
  pushStore.set(saved);
  return saved;
}

export class PushDenied extends Error {}

/** Demande la permission (si besoin), abonne ce navigateur et enregistre les préférences. */
export async function enablePush(publicKey: string, prefs: PushPreferences): Promise<PushPreferences> {
  if (!prefs.publication && prefs.reminder_hour === null) {
    await disablePush();
    return prefs;
  }
  const permission = await Notification.requestPermission();
  if (permission !== "granted") throw new PushDenied();
  const reg = await registration();
  const sub = (await reg.pushManager.getSubscription()) ?? (await reg.pushManager.subscribe({ userVisibleOnly: true, applicationServerKey: keyBytes(publicKey) }));
  return save(sub, prefs);
}

/** Désabonne ce navigateur (serveur puis navigateur). */
export async function disablePush(): Promise<void> {
  const sub = await existing();
  if (sub) {
    await api.pushUnsubscribe(sub.endpoint);
    await sub.unsubscribe();
  }
  pushStore.set(null);
}

/**
 * Au démarrage et au changement de compte : l'abonnement a pu disparaître (navigateur nettoyé, permission retirée)
 * ou le compte a changé (le rappel tient compte de la une du compte). On réaligne le serveur et l'affichage.
 */
export async function syncPush(): Promise<void> {
  const prefs = pushStore.get();
  if (!prefs || pushSupport() !== "supported") {
    if (prefs && pushSupport() === "denied") pushStore.set(null);
    return;
  }
  const sub = await existing();
  if (!sub || Notification.permission !== "granted") {
    pushStore.set(null);
    return;
  }
  await save(sub, prefs);
}
