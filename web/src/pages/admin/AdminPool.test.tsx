import { afterEach, describe, expect, it, vi } from "vitest";
import { screen, within } from "@testing-library/react";
import { AppRoutes } from "../../App";
import type { AdminPool } from "../../api/types";
import { renderWithProviders } from "../../test/utils";
import { res, stubFetch } from "../../test/api-stub";
import { formatAge } from "./AdminPoolPage";

afterEach(() => vi.unstubAllGlobals());

const ME = { "GET /api/admin/me": () => res(200, { authenticated: true }) };
const ages = { lt_1d: 41, d1_2: 32, d2_4: 19, d4_plus: 10 };
const report = (over: Partial<AdminPool> = {}): AdminPool => ({
  now: "2026-12-06T10:00:00Z",
  start_hour: 12,
  min_sources: 2,
  current_size: 61,
  days: [
    { edition_date: "2026-12-04", closes_at: "2026-12-04T16:00:00Z", pool: 132, entered: 94, stayed: 38, left: 107, ages },
    { edition_date: "2026-12-05", closes_at: "2026-12-05T16:00:00Z", pool: 102, entered: 66, stayed: 36, left: 96, ages },
  ],
  by_age: [
    { bucket: "lt_1d", topics: 41, avg_articles: 3.7, avg_sources: 3.3, avg_window_articles: 3.7, avg_window_sources: 3.3 },
    { bucket: "d4_plus", topics: 10, avg_articles: 17.6, avg_sources: 7.6, avg_window_articles: 3.3, avg_window_sources: 2.5 },
  ],
  oldest: [
    {
      id: 7, title: "Affaire du financement libyen", first_seen_at: "2026-12-01T10:00:00Z", age_hours: 120,
      article_count: 16, source_count: 9, window_articles: 3, window_sources: 3, days_in_pool: 5,
    },
  ],
  oldest_articles: [
    { topic_id: 7, date: "2026-12-05T16:02:00Z", media: "France Info", title: "Sarkozy assure de nouveau être innocent", url: "https://example.org/a" },
    { topic_id: 7, date: "2026-12-05T16:32:00Z", media: "20 Minutes", title: "Article au lien douteux", url: "javascript:alert(1)" },
  ],
  ...over,
});
const open = () => renderWithProviders(<AppRoutes />, "/admin/bassin");

describe("onglet Bassin", () => {
  it("onglet dans la navigation, clôtures, âges, plus anciens et leurs articles", async () => {
    stubFetch({ ...ME, "GET /api/admin/pool": () => res(200, report()) });
    open();
    expect(await screen.findByRole("heading", { level: 1, name: "Bassin de sujets" })).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Bassin" })).toHaveAttribute("aria-current", "page");
    expect(within((await screen.findByText("Sujets dans le bassin (maintenant)")).closest("div")!).getByText("61")).toBeInTheDocument();
    expect(screen.getByText(/avec la règle actuelle/).closest("p")).toHaveTextContent(/depuis la veille à 12 h\. Un sujet n’en sort donc pas pendant la journée/);

    const [closings, byAge, oldest, articles] = screen.getAllByRole("table");
    const last = within(closings).getAllByRole("row").at(-1)!;
    expect(within(last).getAllByRole("cell").map((c) => c.textContent)).toEqual(["102", "66", "36", "96", "41", "32", "19", "10"]);
    expect(within(byAge).getByRole("rowheader", { name: "4 jours et plus" })).toBeInTheDocument();
    expect(within(byAge).getByText("17,6")).toBeInTheDocument();
    expect(within(oldest).getByRole("link", { name: "Affaire du financement libyen" })).toHaveAttribute("href", "/admin/sujets/7");
    expect(within(oldest).getByText("5,0 j")).toBeInTheDocument();
    expect(within(articles).getByRole("link", { name: /Sarkozy assure/ })).toHaveAttribute("href", "https://example.org/a");
    expect(within(articles).queryByRole("link", { name: /douteux/ })).not.toBeInTheDocument(); // only http(s) links
  });

  it("bassin vide et aucune clôture : messages, pas de tableaux", async () => {
    stubFetch({ ...ME, "GET /api/admin/pool": () => res(200, report({ current_size: 0, days: [], by_age: [], oldest: [], oldest_articles: [] })) });
    open();
    expect(await screen.findByText("Aucune clôture passée.")).toBeInTheDocument();
    expect(screen.getByText("Le bassin est vide.")).toBeInTheDocument();
    expect(screen.queryByRole("table")).not.toBeInTheDocument();
  });

  it("erreur : message", async () => {
    stubFetch({ ...ME, "GET /api/admin/pool": () => res(500, { detail: "boom" }) });
    open();
    expect(await screen.findByRole("alert")).toHaveTextContent("Impossible de charger le bassin");
  });

  it("âge : heures sous un jour, jours au-delà", () => {
    expect(formatAge(21.7)).toBe("21 h");
    expect(formatAge(122)).toBe("5,1 j");
  });
});
