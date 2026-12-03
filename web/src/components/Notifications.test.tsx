import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { renderApp } from "../test/utils";
import { bodiesOf, res, stubFetch, type Handler } from "../test/api-stub";
import { pushStore } from "../lib/push";

const ENDPOINT = "https://fcm.googleapis.com/fcm/send/abc";
const KEY = "BCVxsr7N_eNgVRqvHtD0zTZsEc6-VV-JvLexhqUzORcxaOzi6-AYWXvTBHm4bjyPjs7Vd8pZGH6SRpkNtoIAiw4";
const HOUR = 3_600_000;

function current() {
  const now = Date.now();
  const close = now + 6 * HOUR; // journée
  return {
    edition: null,
    next_close_at: new Date(close).toISOString(),
    server_time: new Date(now).toISOString(),
    day_starts_at: new Date(close - 13 * HOUR).toISOString(),
    composers: null,
  };
}

function stub(enabled = true, routes: Record<string, Handler> = {}) {
  return stubFetch({
    "GET /api/me": () => res(401, {}),
    "GET /api/edition/current": () => res(200, current()),
    "GET /api/push/config": () => res(200, { enabled, public_key: enabled ? KEY : null, reminder_hours: [9, 12, 16] }),
    "PUT /api/push/subscription": (init) => {
      const b = JSON.parse(String(init?.body));
      return res(200, { publication: b.publication, reminder_hour: b.reminder_hour });
    },
    "DELETE /api/push/subscription": () => res(204),
    ...routes,
  });
}

/** Navigateur capable de Web Push (jsdom n'en a pas) : service worker, PushManager, Notification. */
function fakeBrowserPush({ permission = "default", answer = "granted", subscribed = false } = {}) {
  const sub = {
    endpoint: ENDPOINT,
    toJSON: () => ({ endpoint: ENDPOINT, keys: { p256dh: "P256", auth: "AUTH" } }),
    unsubscribe: vi.fn(async () => true),
  };
  let current: typeof sub | null = subscribed ? sub : null;
  const pushManager = {
    getSubscription: vi.fn(async () => current),
    subscribe: vi.fn(async () => {
      current = sub;
      return sub;
    }),
  };
  const reg = { pushManager };
  Object.defineProperty(navigator, "serviceWorker", {
    configurable: true,
    value: { register: vi.fn(async () => reg), ready: Promise.resolve(reg), getRegistration: vi.fn(async () => reg) },
  });
  vi.stubGlobal("PushManager", function PushManager() {});
  const notification = {
    permission,
    requestPermission: vi.fn(async () => {
      notification.permission = answer;
      return answer;
    }),
  };
  vi.stubGlobal("Notification", notification);
  return { sub, pushManager, notification };
}

async function openFromMenu(user: ReturnType<typeof userEvent.setup>) {
  await user.click(screen.getByRole("button", { name: "Ouvrir le menu" }));
  const menu = screen.getByRole("navigation", { name: "Menu" });
  await user.click(await within(menu).findByRole("button", { name: /Notifications et rappel/ }));
  return screen.findByRole("dialog", { name: "Ne ratez pas la une" });
}

beforeEach(() => {
  window.localStorage.clear();
  pushStore.reload();
});
afterEach(() => {
  vi.unstubAllGlobals();
  delete (navigator as unknown as Record<string, unknown>).serviceWorker;
});

describe("Notifications", () => {
  it("serveur sans clé : ni entrée de menu ni ligne de rappel", async () => {
    fakeBrowserPush();
    stub(false);
    const user = userEvent.setup();
    renderApp("/");
    await screen.findByTestId("countdown");
    expect(screen.queryByRole("button", { name: /rappel pour composer/i })).toBeNull();
    await user.click(screen.getByRole("button", { name: "Ouvrir le menu" }));
    expect(within(screen.getByRole("navigation", { name: "Menu" })).queryByRole("button", { name: /Notifications/ })).toBeNull();
  });

  it("autoriser : permission, abonnement avec la clé publique, préférences enregistrées", async () => {
    const { pushManager, notification } = fakeBrowserPush();
    const fetch = stub();
    const user = userEvent.setup();
    renderApp("/");
    const dialog = await openFromMenu(user);
    expect(within(dialog).getByRole("switch", { name: "Parution de la une" })).toHaveAttribute("aria-checked", "true");
    expect(within(dialog).getByRole("button", { name: "Aucun" })).toHaveAttribute("aria-pressed", "true");
    await user.click(within(dialog).getByRole("button", { name: "16 h" }));
    await user.click(within(dialog).getByRole("button", { name: "Autoriser les notifications" }));
    await waitFor(() => expect(bodiesOf(fetch, "PUT /api/push/subscription")).toHaveLength(1));
    expect(notification.requestPermission).toHaveBeenCalled();
    const opts = pushManager.subscribe.mock.calls[0] as unknown as [{ userVisibleOnly: boolean; applicationServerKey: Uint8Array }];
    expect(opts[0].userVisibleOnly).toBe(true);
    expect(opts[0].applicationServerKey).toHaveLength(65);
    expect(bodiesOf(fetch, "PUT /api/push/subscription")[0]).toEqual({
      endpoint: ENDPOINT, keys: { p256dh: "P256", auth: "AUTH" }, publication: true, reminder_hour: 16,
    });
    expect(await within(dialog).findByText("C’est enregistré.")).toBeInTheDocument();
    expect(pushStore.get()).toEqual({ publication: true, reminder_hour: 16 });
  });

  it("refus du navigateur : message clair, rien d'enregistré", async () => {
    fakeBrowserPush({ answer: "denied" });
    const fetch = stub();
    const user = userEvent.setup();
    renderApp("/");
    const dialog = await openFromMenu(user);
    await user.click(within(dialog).getByRole("button", { name: "Autoriser les notifications" }));
    expect(await within(dialog).findByText(/Votre navigateur a refusé les notifications/)).toBeInTheDocument();
    expect(bodiesOf(fetch, "PUT /api/push/subscription")).toHaveLength(0);
    expect(pushStore.get()).toBeNull();
  });

  it("iPhone hors écran d'accueil : explique comment l'ajouter", async () => {
    vi.stubGlobal("navigator", Object.create(navigator, { userAgent: { value: "Mozilla/5.0 (iPhone; CPU iPhone OS 17_0 like Mac OS X)" } }));
    stub();
    const user = userEvent.setup();
    renderApp("/");
    const dialog = await openFromMenu(user);
    expect(within(dialog).getByText(/Sur l’écran d’accueil/)).toBeInTheDocument();
    expect(within(dialog).queryByRole("button", { name: "Autoriser les notifications" })).toBeNull();
  });

  it("journée : la ligne de rappel ouvre le réglage avec 12 h présélectionné", async () => {
    fakeBrowserPush();
    stub();
    const user = userEvent.setup();
    renderApp("/");
    await user.click(await screen.findByRole("button", { name: /Recevoir un rappel pour composer/ }));
    const dialog = await screen.findByRole("dialog", { name: "Ne ratez pas la une" });
    expect(within(dialog).getByRole("button", { name: "12 h" })).toHaveAttribute("aria-pressed", "true");
  });

  it("abonné : la journée affiche l'heure du rappel ; désactiver désabonne le navigateur et le serveur", async () => {
    const { sub } = fakeBrowserPush({ permission: "granted", subscribed: true });
    pushStore.set({ publication: true, reminder_hour: 9 });
    const fetch = stub();
    const user = userEvent.setup();
    renderApp("/");
    expect(await screen.findByRole("button", { name: /Rappel à 9 h si votre une n’est pas complète/ })).toBeInTheDocument();
    await waitFor(() => expect(bodiesOf(fetch, "PUT /api/push/subscription")).toHaveLength(1)); // réaligné au démarrage
    const dialog = await openFromMenu(user);
    await user.click(within(dialog).getByRole("button", { name: "Désactiver les notifications" }));
    expect(await within(dialog).findByText("Notifications désactivées.")).toBeInTheDocument();
    expect(bodiesOf(fetch, "DELETE /api/push/subscription")).toEqual([{ endpoint: ENDPOINT }]);
    expect(sub.unsubscribe).toHaveBeenCalled();
    expect(pushStore.get()).toBeNull();
  });

  it("préférences locales sans abonnement du navigateur (nettoyé) : oubliées au démarrage", async () => {
    fakeBrowserPush({ permission: "granted", subscribed: false });
    pushStore.set({ publication: true, reminder_hour: null });
    stub();
    renderApp("/");
    await waitFor(() => expect(pushStore.get()).toBeNull());
    expect(await screen.findByRole("button", { name: /Recevoir un rappel pour composer/ })).toBeInTheDocument();
  });
});
