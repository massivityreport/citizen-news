import { describe, expect, it } from "vitest";
import { formatEditionDay, formatEditionShort, formatParisDateTime, formatParisHour, nextDay, parisDate } from "./format";

describe("cycle des éditions : heure de Paris", () => {
  it("jour d'édition avec le jour de la semaine, « 1er »", () => {
    expect(formatEditionDay("2026-12-02")).toBe("mercredi 2 décembre");
    expect(formatEditionDay("2026-12-01")).toBe("mardi 1er décembre");
    expect(formatEditionShort("2026-12-01")).toBe("1er décembre");
    expect(formatEditionDay("pas une date")).toBe("pas une date");
  });

  it("heure de clôture à Paris, hiver comme été", () => {
    expect(formatParisHour("2026-12-02T16:00:00Z")).toBe("17 h");
    expect(formatParisHour("2026-07-02T15:00:00Z")).toBe("17 h");
    expect(formatParisHour("2026-12-01T17:11:00Z")).toBe("18 h 11");
  });

  it("date et heure de composition", () => {
    expect(formatParisDateTime("2026-12-01T17:11:30Z")).toBe("1er décembre à 18 h 11");
    expect(formatParisDateTime("invalide")).toBe("");
  });

  it("date locale de Paris et lendemain", () => {
    expect(parisDate("2026-12-01T23:30:00Z")).toBe("2026-12-02"); // déjà le 2 à Paris
    expect(nextDay("2026-12-31")).toBe("2027-01-01");
  });
});
