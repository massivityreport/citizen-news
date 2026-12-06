import { Link } from "react-router-dom";
import { useAdminPool } from "../../api/hooks";
import type { AdminPool, AgeBucket } from "../../api/types";
import { usePageTitle } from "../../components/usePageTitle";
import { formatEditionDate, formatFull, safeHref } from "../../lib/format";
import styles from "./Admin.module.css";

export const AGE_LABELS: Record<AgeBucket, string> = {
  lt_1d: "moins d’1 jour",
  d1_2: "1 à 2 jours",
  d2_4: "2 à 4 jours",
  d4_plus: "4 jours et plus",
};
const BUCKETS = Object.keys(AGE_LABELS) as AgeBucket[];

const decimal = new Intl.NumberFormat("fr-FR", { minimumFractionDigits: 1, maximumFractionDigits: 1 });
const shortDate = new Intl.DateTimeFormat("fr-FR", { weekday: "short", day: "numeric", month: "short", timeZone: "UTC" });
const dateTime = new Intl.DateTimeFormat("fr-FR", { day: "numeric", month: "short", hour: "2-digit", minute: "2-digit" });

/** « 21 h » sous un jour, « 5,0 j » au-delà. */
export function formatAge(hours: number): string {
  return hours < 24 ? `${Math.floor(hours)} h` : `${decimal.format(hours / 24)} j`;
}

const editionDay = (date: string) => shortDate.format(Date.parse(`${date}T00:00:00Z`));

/** Onglet Bassin : taille du bassin à chaque clôture, renouvellement, âge des sujets, plus anciens sujets. */
export default function AdminPoolPage() {
  const h1 = usePageTitle("Bassin de sujets");
  const pool = useAdminPool();
  const data = pool.data;
  return (
    <section className={styles.section}>
      <h1 ref={h1} tabIndex={-1}>
        Bassin de sujets
      </h1>
      <div className={styles.pager}>
        <button type="button" className={styles.small} onClick={() => void pool.refetch()} disabled={pool.isFetching}>
          {pool.isFetching ? "Actualisation…" : "Actualiser"}
        </button>
        <span className={styles.muted}>
          {data && pool.dataUpdatedAt ? (
            <>Mis à jour à {new Date(pool.dataUpdatedAt).toLocaleTimeString("fr-FR", { hour: "2-digit", minute: "2-digit" })}</>
          ) : null}
        </span>
      </div>

      {pool.isPending && <p role="status">Chargement du bassin…</p>}
      {pool.isError && !data && (
        <p role="alert" className={styles.error}>
          Impossible de charger le bassin. Cliquez sur « Actualiser » pour réessayer.
        </p>
      )}
      {pool.isError && data && (
        <p role="alert" className={styles.error}>
          L’actualisation a échoué : les chiffres affichés peuvent être anciens.
        </p>
      )}
      {data && <PoolReport data={data} />}
    </section>
  );
}

function PoolReport({ data }: { data: AdminPool }) {
  const titles = new Map(data.oldest.map((t) => [t.id, t.title]));
  const detailed = [...new Set(data.oldest_articles.map((a) => a.topic_id))];
  return (
    <>
      <p className={styles.muted} style={{ margin: 0 }}>
        Un sujet est dans le bassin d’une édition quand au moins {data.min_sources} médias différents en ont parlé depuis la veille à{" "}
        {data.start_hour} h. Un sujet n’en sort donc pas pendant la journée. Âge d’un sujet : temps écoulé depuis son premier article. Les jours passés sont reconstitués <strong>avec la règle actuelle</strong>,
        à l’heure de clôture, avec les seuls articles déjà récupérés à ce moment-là.
      </p>
      <dl className={styles.stats}>
        <div>
          <dt>Sujets dans le bassin (maintenant)</dt>
          <dd>{data.current_size}</dd>
        </div>
      </dl>

      <h2>À chaque clôture</h2>
      {data.days.length === 0 ? (
        <p role="status">Aucune clôture passée.</p>
      ) : (
        <div className={styles.tableWrap}>
          <table className={styles.table}>
            <caption>
              Bassin à la clôture de chaque édition ({data.days.length} derniers jours). Entrés, restés, sortis : par rapport à la clôture de la
              veille.
            </caption>
            <thead>
              <tr>
                <th scope="col">Édition</th>
                <th scope="col">Sujets</th>
                <th scope="col">Entrés</th>
                <th scope="col">Restés</th>
                <th scope="col">Sortis</th>
                {BUCKETS.map((b) => (
                  <th key={b} scope="col">
                    Âge : {AGE_LABELS[b]}
                  </th>
                ))}
              </tr>
            </thead>
            <tbody>
              {data.days.map((d) => (
                <tr key={d.edition_date}>
                  <th scope="row">
                    <time dateTime={d.edition_date} title={formatEditionDate(d.edition_date)}>
                      {editionDay(d.edition_date)}
                    </time>
                  </th>
                  <td className={styles.num}>{d.pool}</td>
                  <td className={styles.num}>{d.entered}</td>
                  <td className={styles.num}>{d.stayed}</td>
                  <td className={styles.num}>{d.left}</td>
                  {BUCKETS.map((b) => (
                    <td key={b} className={styles.num}>
                      {d.ages[b]}
                    </td>
                  ))}
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}

      <h2>Le bassin actuel, par âge</h2>
      {data.by_age.length === 0 ? (
        <p role="status">Le bassin est vide.</p>
      ) : (
        <div className={styles.tableWrap}>
          <table className={styles.table}>
            <caption>
              Taille moyenne des sujets selon leur âge. « Depuis la veille » : articles et médias datés depuis la veille à {data.start_hour} h,
              ce qui fait entrer un sujet dans le bassin.
            </caption>
            <thead>
              <tr>
                <th scope="col">Âge</th>
                <th scope="col">Sujets</th>
                <th scope="col">Articles (moyenne)</th>
                <th scope="col">Médias (moyenne)</th>
                <th scope="col">Articles depuis la veille (moyenne)</th>
                <th scope="col">Médias depuis la veille (moyenne)</th>
              </tr>
            </thead>
            <tbody>
              {data.by_age.map((r) => (
                <tr key={r.bucket}>
                  <th scope="row">{AGE_LABELS[r.bucket]}</th>
                  <td className={styles.num}>{r.topics}</td>
                  <td className={styles.num}>{decimal.format(r.avg_articles)}</td>
                  <td className={styles.num}>{decimal.format(r.avg_sources)}</td>
                  <td className={styles.num}>{decimal.format(r.avg_window_articles)}</td>
                  <td className={styles.num}>{decimal.format(r.avg_window_sources)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}

      {data.oldest.length > 0 && (
        <>
          <h2>Les plus anciens sujets du bassin</h2>
          <div className={styles.tableWrap}>
            <table className={styles.table}>
              <caption>
                Les {data.oldest.length} sujets les plus anciens du bassin actuel. Clôtures : nombre des {data.days.length} dernières clôtures où le
                sujet était dans le bassin.
              </caption>
              <thead>
                <tr>
                  <th scope="col">Sujet</th>
                  <th scope="col">Âge</th>
                  <th scope="col">Articles</th>
                  <th scope="col">Médias</th>
                  <th scope="col">Articles depuis la veille</th>
                  <th scope="col">Médias depuis la veille</th>
                  <th scope="col">Clôtures</th>
                </tr>
              </thead>
              <tbody>
                {data.oldest.map((t) => (
                  <tr key={t.id}>
                    <th scope="row">
                      <Link to={`/admin/sujets/${t.id}`}>{t.title || `Sujet ${t.id}`}</Link>
                    </th>
                    <td className={styles.num}>
                      <time dateTime={t.first_seen_at} title={`Premier article : ${formatFull(t.first_seen_at)}`}>
                        {formatAge(t.age_hours)}
                      </time>
                    </td>
                    <td className={styles.num}>{t.article_count}</td>
                    <td className={styles.num}>{t.source_count}</td>
                    <td className={styles.num}>{t.window_articles}</td>
                    <td className={styles.num}>{t.window_sources}</td>
                    <td className={styles.num}>{t.days_in_pool}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </>
      )}

      {detailed.length > 0 && (
        <>
          <h2>Ce qui a fait entrer les plus anciens sujets dans le bassin</h2>
          <div className={styles.tableWrap}>
            <table className={styles.table}>
              <caption>
                Articles des {detailed.length} sujets les plus anciens datés depuis la veille à {data.start_hour} h.
              </caption>
              <thead>
                <tr>
                  <th scope="col">Sujet</th>
                  <th scope="col">Date</th>
                  <th scope="col">Média</th>
                  <th scope="col">Article</th>
                </tr>
              </thead>
              <tbody>
                {data.oldest_articles.map((a) => {
                  const href = safeHref(a.url);
                  return (
                    <tr key={`${a.topic_id}-${a.url}`}>
                      <td>{titles.get(a.topic_id) ?? `Sujet ${a.topic_id}`}</td>
                      <td>
                        <time dateTime={a.date} title={formatFull(a.date)}>
                          {dateTime.format(Date.parse(a.date))}
                        </time>
                      </td>
                      <td>{a.media}</td>
                      <td>
                        {href ? (
                          <a href={href} target="_blank" rel="noopener noreferrer">
                            {a.title}
                          </a>
                        ) : (
                          a.title
                        )}
                      </td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
        </>
      )}
    </>
  );
}
