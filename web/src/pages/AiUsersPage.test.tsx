import { afterEach, describe, expect, it, vi } from "vitest";
import { screen, within } from "@testing-library/react";
import { renderApp } from "../test/utils";
import { res, stubFetch } from "../test/api-stub";
import type { AiUsers, Edition } from "../api/types";

afterEach(() => vi.unstubAllGlobals());

const body = (over: Partial<AiUsers> = {}): AiUsers => ({
  source: { name: "Cluster17", url: "https://cluster17.com/les-clusters/" },
  edition_date: "2026-11-26",
  current_edition_date: "2026-11-27",
  users: [
    {
      key: "cluster-08",
      cluster: 8,
      name: "Les Centristes",
      display_name: "Utilisateur IA · Cluster 8 « Les Centristes » (inspiré par Cluster17)",
      share: 6,
      url: "https://cluster17.com/les-clusters/cluster-8/",
      portrait: "Très européens.",
      picks: [
        { topic_id: 1, title: "Budget voté", reason: "Le budget concerne tout le monde.", rank: 2 },
        { topic_id: 2, title: "Sujet hors une", reason: "", rank: null },
      ],
      composed_today: true,
    },
  ],
  ...over,
});

const routes = (data: AiUsers) => ({
  "GET /api/me": () => res(401, {}),
  "GET /api/ia": () => res(200, data),
});

describe("Page des utilisateurs IA", () => {
  it("présente chaque utilisateur IA, crédite Cluster17 et montre sa une publiée avec ses raisons", async () => {
    stubFetch(routes(body()));
    renderApp("/ia");
    expect(await screen.findByRole("heading", { level: 1, name: "Les utilisateurs IA" })).toBeInTheDocument();
    const card = await screen.findByRole("article", { name: /Utilisateur IA · Cluster 8 « Les Centristes » \(inspiré par Cluster17\)/ });
    expect(within(card).getByRole("link", { name: /Les Centristes.*cluster17\.com/ })).toHaveAttribute(
      "href",
      "https://cluster17.com/les-clusters/cluster-8/",
    );
    expect(within(card).getByText("Budget voté")).toBeInTheDocument();
    expect(within(card).getByText(/n° 2 de la une citoyenne/)).toBeInTheDocument();
    expect(within(card).getByText("« Le budget concerne tout le monde. »")).toBeInTheDocument();
    expect(within(card).getByText(/visible après la clôture/)).toBeInTheDocument();
    const main = screen.getByRole("main").textContent ?? "";
    expect(main).toMatch(/inspiré par/);
    expect(main).toMatch(/négligeable/);
    expect(main).toMatch(/n’est pas affilié à Cluster17/);
  });

  it("avant la première édition : pas de choix, un message", async () => {
    stubFetch(routes(body({ edition_date: null })));
    renderApp("/ia");
    expect(await screen.findByText(/apparaîtront ici après la première clôture/)).toBeInTheDocument();
    expect(screen.queryByText("Budget voté")).not.toBeInTheDocument();
  });
});

describe("Une publiée", () => {
  it("indique combien de participants sont des utilisateurs IA, avec un lien vers /ia", async () => {
    const edition: Edition = { date: "2026-11-26", published_at: "2026-11-26T16:00:00Z", participants: 20, ai_participants: 16, topics: [] };
    stubFetch({ "GET /api/me": () => res(401, {}), "GET /api/editions/2026-11-26": () => res(200, edition) });
    renderApp("/une/2026-11-26");
    const link = await screen.findByRole("link", { name: "16 utilisateurs IA" });
    expect(link).toHaveAttribute("href", "/ia");
    expect(link.parentElement?.textContent).toMatch(/20 participants, dont 16 utilisateurs IA/);
  });
});
