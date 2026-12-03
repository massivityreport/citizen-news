import { Link } from "react-router-dom";
import { useCurrentEdition } from "../api/hooks";
import type { CurrentEdition, Edition } from "../api/types";
import { EditionView, TopicMini, editionPath } from "../components/EditionView";
import { EditionSkeleton, LoadError } from "../components/EditionStates";
import { ArrowRight, ChevronRight } from "../components/icons";
import { useCountdown } from "../components/useCountdown";
import { usePageTitle } from "../components/usePageTitle";
import { useMyScore, usePhase, useUneCount } from "../lib/cycle";
import { MAX_PLACES } from "../lib/draft";
import { formatEditionDate, formatEditionShort, formatParisHour, formatRemaining, parisDate, plural } from "../lib/format";
import styles from "../components/Edition.module.css";

const TITLE = "La une citoyenne";
const previousDay = (date: string) => {
  const t = Date.parse(`${date}T00:00:00Z`);
  return Number.isNaN(t) ? "" : new Date(t - 86_400_000).toISOString().slice(0, 10);
};
const DAY_TITLE = "La une de ce soir se compose maintenant";
/** Sujets de la dernière une montrés dans la journée, sous l'appel à composer. */
const DAY_PREVIEW = 3;

/**
 * Accueil, en deux temps (voir lib/cycle.ts) :
 * - la journée (4 h – 17 h) pousse la composition : compte à rebours, ma une, puis la dernière une en miniatures ;
 * - le soir (17 h – 4 h) met la une publiée en avant, façon journal ; la une de demain reste ouverte, plus discrète.
 */
export default function HomePage() {
  const { data, isPending, isError, refetch, isFetching, dataUpdatedAt } = useCurrentEdition();
  const phase = usePhase(data, dataUpdatedAt);
  const edition = data?.edition ?? null;
  const evening = phase === "evening" && edition !== null;
  const h1 = usePageTitle(evening ? `${TITLE} du ${formatEditionDate(edition.date)}` : TITLE);
  const score = useMyScore(evening ? edition : null);

  if (isPending) return <EditionSkeleton label="Chargement de la une…" />;
  if (isError && !data)
    return (
      <section>
        <h1 ref={h1} tabIndex={-1}>
          {TITLE}
        </h1>
        <LoadError message="Impossible de charger la une pour le moment." onRetry={() => void refetch()} busy={isFetching} />
      </section>
    );

  if (evening)
    return (
      <section>
        <EditionView edition={edition} h1Ref={h1} score={score} />
        <Tomorrow nextCloseAt={data.next_close_at} />
      </section>
    );

  return (
    <section>
      <DayHero data={data} receivedAt={dataUpdatedAt} h1Ref={h1} />
      {edition ? <LastUne edition={edition} nextCloseAt={data.next_close_at} /> : <p className={styles.state}>La première une sera publiée à {formatParisHour(data.next_close_at)}.</p>}
    </section>
  );
}

function DayHero({ data, receivedAt, h1Ref }: { data: CurrentEdition; receivedAt: number; h1Ref: React.Ref<HTMLHeadingElement> }) {
  const remaining = useCountdown(data.next_close_at, data.server_time, receivedAt);
  const count = useUneCount(data.next_close_at);
  const hour = formatParisHour(data.next_close_at);
  const publishing = remaining !== null && remaining <= 0;
  const left = count === null ? null : MAX_PLACES - count;
  return (
    <div className={styles.hero}>
      <div>
        <h1 ref={h1Ref} tabIndex={-1}>
          {DAY_TITLE}
        </h1>
        {publishing ? (
          <p className={styles.heroTimer} role="status">
            Publication en cours…
          </p>
        ) : (
          <>
            <p className={styles.heroTimer} role="timer" aria-label={`Temps restant avant la publication de ${hour}`}>
              <span data-testid="countdown">{remaining !== null ? formatRemaining(remaining) : "—"}</span>
            </p>
            <p className={styles.heroSub}>avant la publication de {hour}</p>
          </>
        )}
      </div>
      {count !== null && (
        <div>
          <div className={styles.slots} aria-hidden="true">
            {Array.from({ length: MAX_PLACES }, (_, i) => (
              <span key={i} className={i < count ? styles.filled : undefined} />
            ))}
          </div>
          <p className={styles.heroUne}>
            {count === 0 ? (
              <>
                <strong>Votre une est vide.</strong> <span>Choisissez jusqu’à {MAX_PLACES} sujets.</span>
              </>
            ) : left === 0 ? (
              <>
                <strong>Votre une est complète.</strong> <span>Modifiable jusqu’à {hour}.</span>
              </>
            ) : (
              <>
                <strong>Votre une : {plural(count, "sujet", "sujets")} sur {MAX_PLACES}.</strong>{" "}
                <span>Il vous reste {plural(left ?? 0, "place", "places")}.</span>
              </>
            )}
          </p>
        </div>
      )}
      <Link to="/composer" className={styles.heroCta}>
        {count ? (count >= MAX_PLACES ? "Revoir ma une" : "Continuer ma une") : "Composer ma une"}
        <ArrowRight size={18} />
      </Link>
      {data.composers !== null && (
        <p className={styles.heroComposers}>{plural(data.composers, "citoyen a", "citoyens ont")} déjà composé leur une aujourd’hui</p>
      )}
    </div>
  );
}

/** La dernière une publiée, en miniatures (3 sujets), sous l'appel à composer. */
function LastUne({ edition, nextCloseAt }: { edition: Edition; nextCloseAt: string }) {
  const shown = edition.topics.slice(0, DAY_PREVIEW);
  const yesterday = edition.date === previousDay(parisDate(nextCloseAt));
  return (
    <section aria-labelledby="last-une">
      <div className={styles.sectionHead}>
        <h2 id="last-une">{yesterday ? "La une d’hier soir" : "La dernière une"}</h2>
        <p>{formatEditionShort(edition.date)}</p>
      </div>
      {shown.length === 0 ? (
        <p className={styles.muted}>Personne n’avait composé de une pour cette édition.</p>
      ) : (
        <ol className={styles.minis}>
          {shown.map((t) => (
            <li key={t.rank}>
              <TopicMini t={t} date={edition.date} level={3} />
            </li>
          ))}
        </ol>
      )}
      <Link to={editionPath(edition.date)} className={styles.seeAll}>
        Voir {edition.topics.length > DAY_PREVIEW ? `les ${edition.topics.length} sujets` : "cette une"}
        <ChevronRight size={16} />
      </Link>
    </section>
  );
}

/** Le soir : la une de demain est déjà ouverte, mais en retrait. */
function Tomorrow({ nextCloseAt }: { nextCloseAt: string }) {
  return (
    <aside className={styles.tomorrow} aria-label="La une de demain">
      <p>
        La une de <strong>demain</strong> est déjà ouverte. Elle paraîtra à {formatParisHour(nextCloseAt)}.
      </p>
      <div className={styles.actions}>
        <Link to="/composer" className={styles.btnSecondary}>
          Composer celle de demain
        </Link>
        <Link to="/archives">Archives des unes</Link>
      </div>
    </aside>
  );
}
