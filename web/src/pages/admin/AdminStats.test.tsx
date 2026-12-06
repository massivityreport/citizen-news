import { afterEach, describe, expect, it, vi } from "vitest";
import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { AppRoutes } from "../../App";
import type { AdminStats } from "../../api/types";
import { renderWithProviders } from "../../test/utils";
import { res, stubFetch } from "../../test/api-stub";

afterEach(() => vi.unstubAllGlobals());

const ME = { "GET /api/admin/me": () => res(200, { authenticated: true }) };
const series = (f: (i: number) => number) =>
  Array.from({ length: 30 }, (_, i) => ({
    date: new Date(Date.UTC(2026, 9, 29 + i)).toISOString().slice(0, 10),
    articles: f(i),
    selections: f(i) * 2,
    pool: i === 29 ? null : f(i) + 40,
  }));
const stats = (over: Partial<AdminStats> = {}): AdminStats => ({
  last_24h: { articles: 1234, selections: 7 },
  total: { articles: 1234567, selections: 234 },
  pool_now: 61,
  series: series((i) => i),
  ...over,
});
const open = () => renderWithProviders(<AppRoutes />, "/admin");

describe("accueil du backoffice", () => {
  it("tuiles avec séparateurs de milliers, unes et bassin, trois courbes, plus de participants", async () => {
    stubFetch({ ...ME, "GET /api/admin/stats": () => res(200, stats()) });
    open();
    const tile = async (label: string) => (await screen.findByText(label)).closest("div")!;
    expect(within(await tile("Articles (24 h)")).getByText(/^1\s234$/)).toBeInTheDocument();
    expect(within(await tile("Articles (total)")).getByText(/^1\s234\s567$/)).toBeInTheDocument();
    expect(within(await tile("Unes enregistrées (24 h)")).getByText("7")).toBeInTheDocument();
    expect(within(await tile("Unes enregistrées (total)")).getByText("234")).toBeInTheDocument();
    expect(within(await tile("Sujets dans le bassin (maintenant)")).getByText("61")).toBeInTheDocument();
    expect(screen.getAllByRole("img")).toHaveLength(3);
    // today's pool (null: closing not passed) is left out: 29 points
    expect(screen.getByRole("img", { name: /Sujets dans le bassin, par jour.*29 points/ })).toBeInTheDocument();
    expect(document.body.textContent).not.toMatch(/participant/i);
    expect(screen.getByRole("img", { name: /Unes enregistrées par jour/ })).toBeInTheDocument();
    expect(document.body.textContent).not.toMatch(/vote|votant/i);
  });

  it("série vide : tuiles à 0 et message en français", async () => {
    const zero = { articles: 0, selections: 0 };
    const empty = series(() => 0).map((d) => ({ ...d, pool: d.pool === null ? null : 0 }));
    stubFetch({ ...ME, "GET /api/admin/stats": () => res(200, stats({ last_24h: zero, total: zero, pool_now: 0, series: empty })) });
    open();
    expect((await screen.findAllByText("Aucune donnée sur les 30 derniers jours.")).length).toBeGreaterThanOrEqual(3);
  });

  it("erreur : message et nouvel essai avec « Actualiser »", async () => {
    let ok = false;
    const fn = stubFetch({ ...ME, "GET /api/admin/stats": () => (ok ? res(200, stats()) : res(500, { detail: "boom" })) });
    open();
    expect(await screen.findByRole("alert")).toHaveTextContent("Impossible de charger les statistiques");
    ok = true;
    await userEvent.click(screen.getByRole("button", { name: "Actualiser" }));
    expect(await screen.findByText("Articles (24 h)")).toBeInTheDocument();
    expect(screen.queryByRole("alert")).not.toBeInTheDocument();
    expect(fn.mock.calls.filter(([u]) => String(u).endsWith("/admin/stats"))).toHaveLength(2);
  });

  it("« Actualiser » recharge les chiffres", async () => {
    let n = 0;
    stubFetch({ ...ME, "GET /api/admin/stats": () => res(200, stats({ last_24h: { articles: ++n, selections: 0 } })) });
    open();
    const tile = async () => (await screen.findByText("Articles (24 h)")).closest("div")!;
    expect(within(await tile()).getByText("1")).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Actualiser" }));
    await waitFor(() => expect(within(screen.getByText("Articles (24 h)").closest("div")!).getByText("2")).toBeInTheDocument());
  });
});
