import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { renderApp } from "./test/utils";

function stubMe(email: string | null) {
  const fn = vi.fn(async (url: string, init?: RequestInit) => {
    if (url === "/api/me") {
      return email
        ? new Response(JSON.stringify({ email }), { status: 200 })
        : new Response(JSON.stringify({ detail: "Non connecté" }), { status: 401 });
    }
    if (url === "/api/auth/logout" && init?.method === "POST") return new Response(null, { status: 204 });
    return new Response("{}", { status: 404 });
  });
  vi.stubGlobal("fetch", fn);
  return fn;
}

beforeEach(() => stubMe(null));
afterEach(() => vi.unstubAllGlobals());

describe("routage", () => {
  it.each([
    ["/", "La une citoyenne"],
    ["/composer", "Composer ma une"],
    ["/jouer", "Composer ma une"],
    ["/archives", "Archives"],
    ["/comment-ca-marche", "Comment ça marche"],
    ["/connexion", "Se connecter"],
  ])("%s affiche le titre « %s »", async (route, title) => {
    renderApp(route);
    expect(await screen.findByRole("heading", { level: 1, name: title })).toBeInTheDocument();
  });

  it("affiche une 404 pour une route inconnue", async () => {
    renderApp("/nimporte-quoi");
    expect(await screen.findByRole("heading", { level: 1, name: /page introuvable/i })).toBeInTheDocument();
    expect(screen.getByRole("link", { name: /retour à la une/i })).toHaveAttribute("href", "/");
  });
});

const HOUR = 3_600_000;
/** État de l'édition : journée (clôture dans 6 h) ou soir (clôture dans 20 h, journée dans 7 h). */
function current(phase: "day" | "evening") {
  const now = Date.now();
  const close = now + (phase === "day" ? 6 : 20) * HOUR;
  return {
    edition: null,
    next_close_at: new Date(close).toISOString(),
    server_time: new Date(now).toISOString(),
    day_starts_at: new Date(close - 13 * HOUR).toISOString(),
    composers: null,
  };
}

function stubWith(phase: "day" | "evening", email: string | null = null) {
  const fn = vi.fn(async (url: string, init?: RequestInit) => {
    if (url === "/api/edition/current") return new Response(JSON.stringify(current(phase)), { status: 200 });
    if (url === "/api/me")
      return email ? new Response(JSON.stringify({ email }), { status: 200 }) : new Response("{}", { status: 401 });
    if (url === "/api/me/une") return new Response(JSON.stringify({ edition_date: "2026-12-03", closes_at: "", open: true, topic_ids: [1, 2, 3] }), { status: 200 });
    if (url === "/api/auth/logout" && init?.method === "POST") return new Response(null, { status: 204 });
    return new Response("{}", { status: 404 });
  });
  vi.stubGlobal("fetch", fn);
}

describe("layout", () => {
  it("expose les landmarks et trois onglets : La Une, Composer, Comment ça marche", async () => {
    renderApp("/");
    expect(screen.getByRole("banner")).toBeInTheDocument();
    expect(screen.getByRole("main")).toBeInTheDocument();
    const nav = screen.getByRole("navigation", { name: /principale/i });
    const labels = within(nav).getAllByRole("link").map((l) => l.textContent);
    expect(labels).toEqual(["La Une", "Composer", "Comment ça marche"]);
    expect(within(screen.getByRole("banner")).queryByRole("button", { name: "Votre avis" })).toBeNull(); // plus dans l'en-tête
  });

  it("propose un lien d'évitement vers le contenu", async () => {
    renderApp("/");
    expect(screen.getByRole("link", { name: /aller au contenu/i })).toHaveAttribute("href", "#contenu");
  });

  it("la journée : barre fixe vers /composer avec le temps restant", async () => {
    stubWith("day");
    renderApp("/archives");
    const bar = await screen.findByTestId("fixed-cta");
    expect(bar).toHaveAttribute("href", "/composer");
    expect(bar).toHaveTextContent(/^5 h 59 · votre une 0\/10Composer ma une$/);
  });

  it("le soir : pas de barre fixe (la une publiée passe d'abord)", async () => {
    stubWith("evening");
    renderApp("/archives");
    await screen.findByRole("heading", { level: 1 });
    await new Promise((r) => setTimeout(r, 20));
    expect(screen.queryByTestId("fixed-cta")).toBeNull();
  });

  it("masque la barre fixe sur /composer", async () => {
    stubWith("day");
    renderApp("/composer");
    await new Promise((r) => setTimeout(r, 20));
    expect(screen.queryByTestId("fixed-cta")).toBeNull();
  });

  it("onglet Composer : badge de ma une dans la journée", async () => {
    stubWith("day", "camille@example.org");
    renderApp("/archives");
    const badge = await screen.findByTestId("une-badge");
    expect(badge).toHaveTextContent("3/10");
    const nav = screen.getByRole("navigation", { name: /principale/i });
    expect(within(nav).getByRole("link", { name: /^Composer.*ma une : 3 sujets sur 10/ })).toHaveAttribute("href", "/composer");
  });

  it("marque le lien actif avec aria-current", async () => {
    renderApp("/comment-ca-marche");
    const nav = screen.getByRole("navigation", { name: /principale/i });
    expect(within(nav).getByRole("link", { name: "Comment ça marche" })).toHaveAttribute("aria-current", "page");
  });
});

describe("menu sandwich", () => {
  it("s'ouvre et se ferme ; contient archives, utilisateurs IA et « Votre avis »", async () => {
    const user = userEvent.setup();
    renderApp("/");
    const toggle = screen.getByRole("button", { name: "Ouvrir le menu" });
    expect(toggle).toHaveAttribute("aria-expanded", "false");
    await user.click(toggle);
    const menu = screen.getByRole("navigation", { name: "Menu" });
    expect(within(menu).getAllByRole("link").map((l) => l.textContent)).toEqual([
      "La Une", "Composer ma une", "Comment ça marche", "Archives des unes", "Les utilisateurs IA", "Se connecter",
    ]);
    expect(within(menu).getByRole("link", { name: "La Une" })).toHaveFocus();
    expect(screen.getByRole("button", { name: "Fermer le menu" })).toHaveAttribute("aria-expanded", "true");
    await user.keyboard("{Escape}");
    expect(screen.queryByRole("navigation", { name: "Menu" })).toBeNull();
    expect(screen.getByRole("button", { name: "Ouvrir le menu" })).toHaveFocus();
  });

  it("« Votre avis » ouvre le formulaire ; un lien ferme le menu", async () => {
    const user = userEvent.setup();
    renderApp("/");
    await user.click(screen.getByRole("button", { name: "Ouvrir le menu" }));
    await user.click(within(screen.getByRole("navigation", { name: "Menu" })).getByRole("button", { name: "Votre avis" }));
    expect(screen.queryByRole("navigation", { name: "Menu" })).toBeNull();
    expect(await screen.findByRole("dialog")).toBeInTheDocument();
    await user.keyboard("{Escape}");
    await user.click(screen.getByRole("button", { name: "Ouvrir le menu" }));
    await user.click(within(screen.getByRole("navigation", { name: "Menu" })).getByRole("link", { name: "Archives des unes" }));
    expect(await screen.findByRole("heading", { level: 1, name: "Archives" })).toBeInTheDocument();
    expect(screen.queryByRole("navigation", { name: "Menu" })).toBeNull();
  });

  it("connecté·e : « Mes unes », l'adresse et « Se déconnecter »", async () => {
    const user = userEvent.setup();
    stubMe("camille@example.org");
    renderApp("/");
    await user.click(await screen.findByRole("button", { name: "Ouvrir le menu" }));
    const menu = await screen.findByRole("navigation", { name: "Menu" });
    expect(await within(menu).findByRole("link", { name: "Mes unes" })).toHaveAttribute("href", "/mes-unes");
    expect(within(menu).getByText("camille@example.org")).toBeInTheDocument();
    await user.click(within(menu).getByRole("button", { name: "Se déconnecter" }));
    expect(await screen.findByRole("link", { name: "Se connecter" })).toBeInTheDocument();
  });
});

describe("zone compte", () => {
  it("propose « Se connecter » (icône) sans session", async () => {
    renderApp("/");
    const link = await screen.findByRole("link", { name: "Se connecter" });
    expect(link).toHaveAttribute("href", "/connexion");
    expect(link.textContent).toBe(""); // icône seule, nom accessible par aria-label
  });

  it("avec session : icône « Se déconnecter », adresse dans le nom accessible", async () => {
    stubMe("camille@example.org");
    renderApp("/");
    const btn = await screen.findByRole("button", { name: "Se déconnecter (camille@example.org)" });
    await userEvent.click(btn);
    expect(await screen.findByRole("link", { name: "Se connecter" })).toBeInTheDocument();
  });
});
