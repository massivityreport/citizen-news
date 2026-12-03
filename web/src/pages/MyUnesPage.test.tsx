import { afterEach, describe, expect, it, vi } from "vitest";
import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { QueryClientProvider } from "@tanstack/react-query";
import { MemoryRouter } from "react-router-dom";
import { AppRoutes } from "../App";
import type { ArchivedUne } from "../api/types";
import { res, stubFetch, type Handler } from "../test/api-stub";
import { makeQueryClient } from "../test/utils";

afterEach(() => vi.unstubAllGlobals());

const archived = (date: string, over: Partial<ArchivedUne> = {}): ArchivedUne => ({
  edition_date: date,
  published: true,
  participants: 12,
  topics: [
    { topic_id: 1, title: "Sujet retenu", rank: 2 },
    { topic_id: 2, title: "Sujet resté dehors", rank: null },
  ],
  ...over,
});

function mount(routes: Record<string, Handler>, path = "/mes-unes") {
  const fn = stubFetch({ "GET /api/me": () => res(200, { email: "a@b.fr" }), ...routes });
  render(
    <QueryClientProvider client={makeQueryClient()}>
      <MemoryRouter initialEntries={[path]}>
        <AppRoutes />
      </MemoryRouter>
    </QueryClientProvider>,
  );
  return fn;
}

describe("Mes unes", () => {
  it("liste mes unes, le rang de mes sujets entrés dans la une citoyenne, et le lien vers l'édition", async () => {
    mount({ "GET /api/me/unes": () => res(200, { items: [archived("2026-12-01")], next_before: null }) });
    const link = await screen.findByRole("link", { name: "Édition du mardi 1er décembre" });
    expect(link).toHaveAttribute("href", "/une/2026-12-01");
    const card = link.closest("li") as HTMLElement;
    expect(within(card).getByText(/1 de vos sujets est entré dans la une citoyenne, sur 2/)).toBeInTheDocument();
    expect(within(card).getByText(/n° 2 de la une citoyenne/)).toBeInTheDocument();
    expect(within(card).getByText("Sujet resté dehors")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /plus anciennes/ })).not.toBeInTheDocument();
  });

  it("édition close pas encore publiée : pas de lien, c'est dit", async () => {
    mount({
      "GET /api/me/unes": () => res(200, { items: [archived("2026-12-02", { published: false, participants: null })], next_before: null }),
    });
    expect(await screen.findByText("Clôturée, en cours de publication.")).toBeInTheDocument();
    expect(screen.queryByRole("link", { name: /Édition du/ })).not.toBeInTheDocument();
  });

  it("pagination : « Voir les unes plus anciennes » passe le curseur", async () => {
    const fn = mount({
      "GET /api/me/unes": (_i, url) =>
        url.includes("before=2026-12-01")
          ? res(200, { items: [archived("2026-11-30")], next_before: null })
          : res(200, { items: [archived("2026-12-01")], next_before: "2026-12-01" }),
    });
    await userEvent.click(await screen.findByRole("button", { name: "Voir les unes plus anciennes" }));
    expect(await screen.findByRole("link", { name: "Édition du lundi 30 novembre" })).toBeInTheDocument();
    expect(fn.mock.calls.map(([u]) => u).filter((u) => u.startsWith("/api/me/unes"))).toEqual([
      "/api/me/unes?limit=20",
      "/api/me/unes?limit=20&before=2026-12-01",
    ]);
  });

  it("aucune une archivée : explication et lien vers la composition", async () => {
    mount({ "GET /api/me/unes": () => res(200, { items: [], next_before: null }) });
    expect(await screen.findByText(/Vous n’avez pas encore de une archivée/)).toBeInTheDocument();
  });

  it("sans compte : invitation à se connecter, aucun appel aux archives", async () => {
    const fn = mount({ "GET /api/me": () => res(401, {}) });
    expect(await screen.findByText(/Connectez-vous pour retrouver/)).toBeInTheDocument();
    expect(fn.mock.calls.some(([u]) => u.startsWith("/api/me/unes"))).toBe(false);
  });

  it("le lien « Mes unes » n'apparaît dans la navigation qu'une fois connecté·e", async () => {
    mount({ "GET /api/me": () => res(401, {}), "GET /api/edition/current": () => res(200, { edition: null, next_close_at: "2026-12-02T16:00:00Z", server_time: "2026-12-02T08:00:00Z" }) }, "/");
    const nav = await screen.findByRole("navigation", { name: "Navigation principale" });
    expect(within(nav).queryByRole("link", { name: "Mes unes" })).not.toBeInTheDocument();
  });

  it("connecté·e : le lien « Mes unes » est dans le menu", async () => {
    mount({ "GET /api/me/unes": () => res(200, { items: [], next_before: null }) });
    await userEvent.click(screen.getByRole("button", { name: "Ouvrir le menu" }));
    const nav = screen.getByRole("navigation", { name: "Menu" });
    expect(await within(nav).findByRole("link", { name: "Mes unes" })).toHaveAttribute("href", "/mes-unes");
  });
});
