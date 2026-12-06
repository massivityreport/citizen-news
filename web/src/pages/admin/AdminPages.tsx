import { useAdminStats } from "../../api/hooks";
import type { AdminStats } from "../../api/types";
import { LineChart } from "../../components/admin/LineChart";
import { usePageTitle } from "../../components/usePageTitle";
import styles from "./Admin.module.css";

const number = new Intl.NumberFormat("fr-FR");

const TILES: { label: string; value: (s: AdminStats) => number }[] = [
  { label: "Articles (24 h)", value: (s) => s.last_24h.articles },
  { label: "Articles (total)", value: (s) => s.total.articles },
  { label: "Unes enregistrées (24 h)", value: (s) => s.last_24h.selections },
  { label: "Unes enregistrées (total)", value: (s) => s.total.selections },
  { label: "Sujets dans le bassin (maintenant)", value: (s) => s.pool_now },
];

type Day = AdminStats["series"][number];

const CURVES: { key: "articles" | "pool" | "selections"; title: string; yLabel: string; description: string }[] = [
  {
    key: "articles",
    title: "Articles ingérés par jour",
    yLabel: "Articles par jour",
    description: "Articles récupérés ce jour-là (date d’ingestion).",
  },
  {
    key: "pool",
    title: "Sujets dans le bassin, par jour",
    yLabel: "Sujets dans le bassin",
    description:
      "Taille du bassin à la clôture de l’édition de ce jour-là, reconstituée avec la règle actuelle. Aujourd’hui n’apparaît qu’après la clôture. Détail dans l’onglet Bassin.",
  },
  {
    key: "selections",
    title: "Unes enregistrées par jour",
    yLabel: "Unes par jour",
    description: "Unes enregistrées ce jour-là (une par compte et par jour au plus).",
  },
];

/** Points d’une courbe : les jours sans valeur (bassin avant la clôture) sont omis ; vide si tout est à 0. */
function points(series: Day[], key: (typeof CURVES)[number]["key"]) {
  const known = series.flatMap((d) => (d[key] === null ? [] : [{ date: d.date, value: d[key] as number }]));
  return known.every((p) => p.value === 0) ? [] : known;
}

/** Accueil du backoffice : chiffres clés et courbes sur 30 jours (jours en UTC). */
export function AdminHomePage() {
  const h1 = usePageTitle("Administration");
  const stats = useAdminStats();
  const data = stats.data;
  return (
    <section className={styles.section}>
      <h1 ref={h1} tabIndex={-1}>
        Administration
      </h1>
      <div className={styles.pager}>
        <button type="button" className={styles.small} onClick={() => void stats.refetch()} disabled={stats.isFetching}>
          {stats.isFetching ? "Actualisation…" : "Actualiser"}
        </button>
        <span className={styles.muted}>
          {data && stats.dataUpdatedAt ? (
            <>Mis à jour à {new Date(stats.dataUpdatedAt).toLocaleTimeString("fr-FR", { hour: "2-digit", minute: "2-digit" })}</>
          ) : null}
        </span>
      </div>

      {stats.isPending && <p role="status">Chargement des statistiques…</p>}
      {stats.isError && !data && (
        <p role="alert" className={styles.error}>
          Impossible de charger les statistiques. Cliquez sur « Actualiser » pour réessayer.
        </p>
      )}
      {stats.isError && data && (
        <p role="alert" className={styles.error}>
          L’actualisation a échoué : les chiffres affichés peuvent être anciens.
        </p>
      )}

      {data && (
        <>
          <h2>Chiffres clés</h2>
          <dl className={styles.stats}>
            {TILES.map((t) => (
              <div key={t.label}>
                <dt>{t.label}</dt>
                <dd>{number.format(t.value(data))}</dd>
              </div>
            ))}
          </dl>
          <p className={styles.muted}>« 24 h » : les dernières 24 heures glissantes. Articles : selon la date d’ingestion.</p>

          <h2>Les 30 derniers jours</h2>
          {CURVES.map((c) => {
            return (
              <div key={c.key} className={styles.section}>
                <p style={{ margin: 0 }}>
                  <strong>{c.title}</strong>
                  <br />
                  <span className={styles.muted}>{c.description}</span>
                </p>
                <LineChart
                  title={`${c.title}, 30 derniers jours`}
                  yLabel={c.yLabel}
                  emptyText="Aucune donnée sur les 30 derniers jours."
                  series={[
                    {
                      id: c.key,
                      label: c.title,
                      points: points(data.series, c.key),
                    },
                  ]}
                />
              </div>
            );
          })}
          <p className={styles.muted}>Jours en UTC, aujourd’hui compris.</p>
        </>
      )}
    </section>
  );
}
