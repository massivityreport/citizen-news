import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { act, fireEvent, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { renderApp } from "../test/utils";
import { res, stubFetch, type Handler } from "../test/api-stub";
import { draftStore } from "../lib/draftStore";
import type { CurrentEdition, Edition, EditionTopic } from "../api/types";

// Journée : 11 h à Paris (10:00Z), clôture à 17 h (16:00Z), journée ouverte depuis 4 h (03:00Z).
const NOW = "2026-11-27T10:00:00Z";
const CLOSE = "2026-11-27T16:00:00Z";
const DAY_START = "2026-11-27T03:00:00Z";
// Soir : 21 h à Paris la veille.
const EVENING = "2026-11-26T20:00:00Z";

const topic = (over: Partial<EditionTopic> = {}): EditionTopic => ({
  rank: 1,
  topic_id: 12,
  title: "Pénurie de médecins",
  summary: "Des délais de trois mois.",
  sources: [
    { name: "Le Monde", url: "https://example.org/a", title: "Titre A", published_at: "2026-11-26T09:00:00Z" },
    { name: "Piégé", url: "javascript:alert(1)", title: "x", published_at: "2026-11-26T09:00:00Z" },
  ],
  source_count: 5,
  article_count: 9,
  approvals: 80,
  proportion: 0.667,
  image_url: null,
  ...over,
});

const edition = (over: Partial<Edition> = {}): Edition => ({
  date: "2026-11-26",
  published_at: "2026-11-26T16:00:00Z",
  ai_participants: 0,
  participants: 120,
  topics: [
    topic(),
    topic({ rank: 2, topic_id: 7, title: "Budget", summary: "Le texte est adopté.", approvals: 1, proportion: 1 / 120, source_count: 1 }),
  ],
  ...over,
});

const day = (e: Edition | null, over: Partial<CurrentEdition> = {}): CurrentEdition => ({
  edition: e,
  next_close_at: CLOSE,
  server_time: NOW,
  day_starts_at: DAY_START,
  composers: null,
  ...over,
});
const evening = (e: Edition | null): CurrentEdition => day(e, { server_time: EVENING });

const stub = (body: CurrentEdition, routes: Record<string, Handler> = {}) =>
  stubFetch({ "GET /api/me": () => res(401, {}), "GET /api/edition/current": () => res(200, body), ...routes });

beforeEach(() => draftStore.clear());
afterEach(() => vi.unstubAllGlobals());

describe("Accueil, le soir : la une publiée façon journal", () => {
  it("manchette : date, participants, partage ; titre du document", async () => {
    stub(evening(edition()));
    renderApp("/");
    const h1 = await screen.findByRole("heading", { level: 1 });
    expect(h1).toHaveTextContent(/^La une citoyennejeudi 26 novembre 2026$/);
    expect(screen.getByText(/Choisie par/)).toHaveTextContent("Choisie par 120 participants · publiée à 17 h");
    expect(screen.getByRole("button", { name: "Partager cette une" })).toBeInTheDocument();
    expect(document.title).toBe("La une citoyenne du 26 novembre 2026 — Citizen News");
    expect(screen.getAllByRole("heading", { level: 2 }).map((h) => h.textContent)).toEqual(["Pénurie de médecins", "Budget"]);
  });

  it("sujet n° 1 en grand : part des unes, chapeau, médias et articles, lien vers sa page", async () => {
    stub(evening(edition()));
    renderApp("/");
    const lead = await screen.findByRole("article", { name: "Pénurie de médecins" });
    expect(within(lead).getByText("Sujet n° 1")).toBeInTheDocument();
    expect(within(lead).getByText("Dans 67 % des unes")).toBeInTheDocument();
    expect(within(lead).getByText("Des délais de trois mois.")).toBeInTheDocument();
    expect(within(lead).getByRole("link", { name: "Pénurie de médecins" })).toHaveAttribute("href", "/une/2026-11-26/1");
    expect(within(lead).getByRole("link", { name: "5 médias · 9 articles" })).toHaveAttribute("href", "/une/2026-11-26/1");
    // les sources sont sur la page du sujet, plus sur la carte
    expect(within(lead).queryByRole("link", { name: /Le Monde/ })).toBeNull();
  });

  it("les suivants en miniatures, chapeau compris", async () => {
    stub(evening(edition()));
    renderApp("/");
    const mini = await screen.findByRole("article", { name: "Budget" });
    expect(within(mini).getByText("Sujet n° 2")).toBeInTheDocument();
    expect(within(mini).getByText(/1 média$/)).toHaveTextContent("1 % des unes · 1 média");
    expect(within(mini).getByText("Le texte est adopté.")).toBeInTheDocument();
    expect(within(mini).getByRole("link", { name: "Budget" })).toHaveAttribute("href", "/une/2026-11-26/2");
  });

  it("image en hotlink sans referrer, retirée proprement si elle ne charge pas", async () => {
    stub(evening(edition({ topics: [topic({ image_url: "https://img.example.org/a.jpg" }), topic({ rank: 2, title: "Budget" })] })));
    renderApp("/");
    const card = await screen.findByRole("article", { name: "Pénurie de médecins" });
    const img = within(card).getByRole("img", { name: "Illustration : Pénurie de médecins" });
    expect(img).toHaveAttribute("referrerpolicy", "no-referrer");
    expect(within(screen.getByRole("article", { name: "Budget" })).queryByRole("img")).toBeNull();
    fireEvent.error(img);
    expect(within(card).queryByRole("img")).toBeNull();
  });

  it("la une de demain reste accessible, en retrait ; pas d'appel à composer en tête", async () => {
    stub(evening(edition()));
    renderApp("/");
    const aside = await screen.findByRole("complementary", { name: "La une de demain" });
    expect(within(aside).getByRole("link", { name: "Composer celle de demain" })).toHaveAttribute("href", "/composer");
    expect(screen.queryByTestId("countdown")).toBeNull();
    expect(screen.queryByTestId("fixed-cta")).toBeNull();
  });

  it("édition sans sujet : message honnête", async () => {
    stub(evening(edition({ participants: 0, topics: [] })));
    renderApp("/");
    expect(await screen.findByText(/Personne n’a encore composé de une/)).toBeInTheDocument();
    expect(screen.getByText(/0 participant\b/)).toBeInTheDocument();
    expect(screen.queryByRole("article")).toBeNull();
  });

  it("connecté·e : mon retour personnel et mes sujets marqués", async () => {
    stubFetch({
      "GET /api/me": () => res(200, { email: "a@b.fr" }),
      "GET /api/me/une": () => res(200, { edition_date: "2026-11-27", closes_at: CLOSE, open: true, topic_ids: [] }),
      "GET /api/edition/current": () => res(200, evening(edition())),
      "GET /api/me/unes": () =>
        res(200, {
          items: [
            { edition_date: "2026-11-26", published: true, participants: 120, topics: [
              { topic_id: 12, title: "Pénurie de médecins", rank: 1 },
              { topic_id: 99, title: "Autre", rank: null },
            ] },
          ],
          next_before: null,
        }),
    });
    renderApp("/");
    const score = await screen.findByTestId("my-score");
    expect(score).toHaveTextContent("1 sur 2 de vos sujets est à la une.");
    expect(within(screen.getByRole("article", { name: "Pénurie de médecins" })).getByText("dans la vôtre")).toBeInTheDocument();
    expect(within(screen.getByRole("article", { name: "Budget" })).queryByText("dans la vôtre")).toBeNull();
  });
});

describe("Accueil, la journée : on pousse la composition", () => {
  it("compte à rebours, ma une vide, appel à composer", async () => {
    stub(day(edition()));
    renderApp("/");
    expect(await screen.findByRole("heading", { level: 1, name: "La une de ce soir se compose maintenant" })).toBeInTheDocument();
    expect(screen.getByTestId("countdown")).toHaveTextContent(/^(6 h 00|5 h 59) min$/); // horloge réelle
    expect(screen.getByText("avant la publication de 17 h")).toBeInTheDocument();
    expect(screen.getByText("Votre une est vide.")).toBeInTheDocument();
    const cta = screen.getByRole("link", { name: "Composer ma une" });
    expect(cta).toHaveAttribute("href", "/composer");
    expect(document.title).toBe("La une citoyenne — Citizen News");
  });

  it("brouillon commencé : places restantes, « Continuer ma une »", async () => {
    draftStore.set({ editionDate: "2026-11-27", ids: [1, 2, 3] });
    stub(day(edition()));
    renderApp("/");
    expect(await screen.findByText("Votre une : 3 sujets sur 10.")).toBeInTheDocument();
    expect(screen.getByText("Il vous reste 7 places.")).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Continuer ma une" })).toHaveAttribute("href", "/composer");
  });

  it("un brouillon d'une autre édition ne compte pas", async () => {
    draftStore.set({ editionDate: "2026-11-20", ids: [1, 2] });
    stub(day(edition()));
    renderApp("/");
    expect(await screen.findByText("Votre une est vide.")).toBeInTheDocument();
  });

  it("nombre de citoyens qui ont composé : seulement s'il est donné (au-dessus du seuil)", async () => {
    stub(day(edition(), { composers: 412 }));
    renderApp("/");
    expect(await screen.findByText("412 citoyens ont déjà composé leur une aujourd’hui")).toBeInTheDocument();
  });

  it("sous le seuil : rien", async () => {
    stub(day(edition()));
    renderApp("/");
    await screen.findByTestId("countdown");
    expect(screen.queryByText(/déjà composé/)).toBeNull();
  });

  it("la dernière une en entier sous l'appel à composer, titres un niveau plus bas", async () => {
    const topics = Array.from({ length: 5 }, (_, i) =>
      topic({ rank: i + 1, topic_id: 10 + i, title: `Sujet ${i + 1}`, image_url: `https://img.example.org/${i}.jpg` }),
    );
    stub(day(edition({ topics })));
    renderApp("/");
    expect(await screen.findByRole("heading", { level: 1, name: "La une de ce soir se compose maintenant" })).toBeInTheDocument();
    expect(screen.getByRole("heading", { level: 2, name: /La une citoyenne/ })).toHaveTextContent(/jeudi 26 novembre 2026/i);
    expect(screen.getAllByRole("heading", { level: 3 }).map((h) => h.textContent)).toEqual(["Sujet 1", "Sujet 2", "Sujet 3", "Sujet 4", "Sujet 5"]);
    expect(screen.getAllByText("Des délais de trois mois.")).toHaveLength(5);
    // every topic has its full-width image, none is a thumbnail
    for (let i = 1; i <= 5; i++) {
      const img = within(screen.getByRole("article", { name: `Sujet ${i}` })).getByRole("img", { name: `Illustration : Sujet ${i}` });
      expect(img.parentElement?.className).not.toMatch(/thumb/);
    }
  });

  it("aucune édition encore : la première paraîtra à 17 h", async () => {
    stub(day(null));
    renderApp("/");
    expect(await screen.findByText("La première une sera publiée à 17 h.")).toBeInTheDocument();
    expect(screen.queryByRole("article")).toBeNull();
  });

  it("propose de réessayer après une erreur", async () => {
    let calls = 0;
    stubFetch({
      "GET /api/me": () => res(401, {}),
      "GET /api/edition/current": () => (++calls === 1 ? res(500, {}) : res(200, evening(edition()))),
    });
    renderApp("/");
    expect(await screen.findByRole("alert")).toHaveTextContent(/Impossible de charger/);
    await userEvent.click(screen.getByRole("button", { name: "Réessayer" }));
    expect(await screen.findByRole("article", { name: "Pénurie de médecins" })).toBeInTheDocument();
  });
});

describe("Compte à rebours de la journée", () => {
  beforeEach(() => vi.useFakeTimers({ toFake: ["Date", "setInterval", "clearInterval"], now: new Date(NOW) }));
  afterEach(() => vi.useRealTimers());

  async function load(body: CurrentEdition) {
    stub(body);
    renderApp("/");
    // fetch/Promise réels : on laisse la file de micro-tâches se vider sans horloge fausse sur setTimeout
    await vi.waitFor(() => expect(screen.getByTestId("countdown")).toBeInTheDocument());
  }

  it("sans les secondes au-delà d'une heure, à la seconde ensuite", async () => {
    await load(day(edition(), { next_close_at: "2026-11-27T11:00:30Z" }));
    expect(screen.getByTestId("countdown")).toHaveTextContent("1 h 00 min");
    act(() => vi.advanceTimersByTime(31_000));
    expect(screen.getByTestId("countdown")).toHaveTextContent("59 min 59 s");
  });

  it("corrige le décalage entre l'horloge du lecteur et server_time", async () => {
    // le lecteur retarde de 1 h : le serveur dit 10:00, l'appareil 09:00
    vi.setSystemTime(new Date("2026-11-27T09:00:00Z"));
    await load(day(edition()));
    expect(screen.getByTestId("countdown")).toHaveTextContent("6 h 00 min");
  });

  it("n'est pas une zone live (pas d'annonce chaque seconde) et expose un nom", async () => {
    await load(day(edition()));
    const timer = screen.getByRole("timer");
    expect(timer).not.toHaveAttribute("aria-live", "assertive");
    expect(timer).toHaveAccessibleName("Temps restant avant la publication de 17 h");
    expect(document.querySelector("[aria-live]")).toBeNull();
  });

  it("à l'heure dite : « Publication en cours… »", async () => {
    await load(day(edition(), { next_close_at: "2026-11-27T10:00:02Z" }));
    act(() => vi.advanceTimersByTime(3000));
    expect(screen.getByText("Publication en cours…")).toBeInTheDocument();
  });

  it("4 h : le soir bascule en journée sans recharger", async () => {
    vi.setSystemTime(new Date("2026-11-27T02:59:50Z"));
    stub(day(edition(), { server_time: "2026-11-27T02:59:50Z" }));
    renderApp("/");
    await vi.waitFor(() => expect(screen.getByRole("heading", { level: 1 })).toHaveTextContent(/La une citoyenne/));
    act(() => vi.advanceTimersByTime(15_000));
    expect(screen.getByRole("heading", { level: 1, name: "La une de ce soir se compose maintenant" })).toBeInTheDocument();
  });
});
