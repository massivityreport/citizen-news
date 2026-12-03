import { afterEach, describe, expect, it, vi } from "vitest";
import { screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { renderApp } from "../test/utils";
import { res, stubFetch, type Handler } from "../test/api-stub";
import type { Edition, EditionTopic, Source } from "../api/types";

const src = (n: number, over: Partial<Source> = {}): Source => ({
  name: `Média ${n}`,
  url: `https://example.org/${n}`,
  title: `Article ${n}`,
  published_at: "2026-11-26T09:00:00Z",
  ...over,
});

const topic = (over: Partial<EditionTopic> = {}): EditionTopic => ({
  rank: 1,
  topic_id: 12,
  title: "Pénurie de médecins",
  summary: "Des délais de trois mois pour un rendez-vous.",
  sources: [src(1), src(2)],
  source_count: 2,
  article_count: 3,
  approvals: 80,
  proportion: 0.667,
  image_url: null,
  ...over,
});

const edition: Edition = {
  date: "2026-11-26",
  published_at: "2026-11-26T16:00:00Z",
  participants: 120,
  ai_participants: 0,
  topics: [topic(), topic({ rank: 2, topic_id: 7, title: "Budget" }), topic({ rank: 3, topic_id: null, title: "Sujet retiré" })],
};

function mount(path: string, routes: Record<string, Handler> = {}) {
  const fn = stubFetch({
    "GET /api/me": () => res(401, {}),
    "GET /api/editions/2026-11-26": () => res(200, edition),
    ...routes,
  });
  renderApp(path);
  return fn;
}

afterEach(() => vi.unstubAllGlobals());

describe("Page d'un sujet de la une", () => {
  it("tout ce que la une sait du sujet, puis TOUS ses articles", async () => {
    const articles = [src(1, { title: "Le plus récent" }), src(1, { url: "https://example.org/1b", title: "Du même média" }), src(2), src(3, { url: "javascript:alert(1)", title: "Piégé" })];
    mount("/une/2026-11-26/1", { "GET /api/topics/12/articles": () => res(200, { topic_id: 12, articles }) });
    expect(await screen.findByRole("heading", { level: 1, name: "Pénurie de médecins" })).toBeInTheDocument();
    expect(document.title).toBe("Pénurie de médecins — Citizen News");
    expect(screen.getByText("Des délais de trois mois pour un rendez-vous.")).toBeInTheDocument();
    expect(screen.getByText("Dans 67 % des unes · 80 unes sur 120")).toBeInTheDocument();
    expect(screen.getByRole("link", { name: /La une du 26 novembre/ })).toHaveAttribute("href", "/une/2026-11-26");
    const list = await screen.findByRole("region", { name: "Les 4 articles, du plus récent au plus ancien" });
    const links = within(list).getAllByRole("link");
    expect(links.map((a) => a.getAttribute("href"))).toEqual(["https://example.org/1", "https://example.org/1b", "https://example.org/2"]);
    expect(links[0]).toHaveAttribute("target", "_blank");
    expect(links[0]).toHaveAttribute("rel", "noopener noreferrer");
    expect(within(list).getByText("Piégé")).toBeInTheDocument(); // affiché, jamais en lien
  });

  it("plus de 20 articles : les autres sur demande", async () => {
    const articles = Array.from({ length: 25 }, (_, i) => src(i));
    mount("/une/2026-11-26/1", { "GET /api/topics/12/articles": () => res(200, { topic_id: 12, articles }) });
    const list = await screen.findByRole("region", { name: /Les 25 articles/ });
    expect(within(list).getAllByRole("link")).toHaveLength(20);
    await userEvent.click(screen.getByRole("button", { name: "Afficher 5 autres articles" }));
    expect(within(list).getAllByRole("link")).toHaveLength(25);
  });

  it("sujet vivant supprimé depuis (404) : les sources figées de l'édition", async () => {
    mount("/une/2026-11-26/1", { "GET /api/topics/12/articles": () => res(404, { detail: "Sujet introuvable." }) });
    expect(await screen.findByText(/Ce sujet a été retiré depuis/)).toBeInTheDocument();
    const list = screen.getByRole("region", { name: "Les sources" });
    expect(within(list).getAllByRole("link").map((a) => a.textContent)).toEqual([
      expect.stringContaining("Article 1"),
      expect.stringContaining("Article 2"),
    ]);
  });

  it("sujet sans topic_id : aucune requête, sources figées", async () => {
    const fn = mount("/une/2026-11-26/3");
    expect(await screen.findByRole("heading", { level: 1, name: "Sujet retiré" })).toBeInTheDocument();
    expect(within(screen.getByRole("region", { name: "Les sources" })).getAllByRole("link")).toHaveLength(2);
    expect(fn.mock.calls.some(([u]) => String(u).includes("/topics/"))).toBe(false);
  });

  it("navigation entre les sujets de la une", async () => {
    mount("/une/2026-11-26/2", { "GET /api/topics/7/articles": () => res(200, { topic_id: 7, articles: [] }) });
    const pager = await screen.findByRole("navigation", { name: "Sujets de la une" });
    expect(within(pager).getByRole("link", { name: /Sujet n° 1.*Pénurie de médecins/ })).toHaveAttribute("href", "/une/2026-11-26/1");
    expect(within(pager).getByRole("link", { name: /Sujet n° 3.*Sujet retiré/ })).toHaveAttribute("href", "/une/2026-11-26/3");
  });

  it("rang absent de la une : sujet introuvable", async () => {
    mount("/une/2026-11-26/9");
    expect(await screen.findByRole("heading", { level: 1, name: "Sujet introuvable" })).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Voir la une" })).toHaveAttribute("href", "/une/2026-11-26");
  });
});
