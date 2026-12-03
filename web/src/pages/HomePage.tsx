import { Link } from "react-router-dom";
import { useCurrentEdition } from "../api/hooks";
import type { CurrentEdition } from "../api/types";
import { EditionView } from "../components/EditionView";
import { EditionSkeleton, LoadError } from "../components/EditionStates";
import { ArrowRight, BellIcon } from "../components/icons";
import { useOpenNotifications, usePushAvailable, usePushPrefs } from "../components/Notifications";
import { useCountdown } from "../components/useCountdown";
import { usePageTitle } from "../components/usePageTitle";
import { useMyScore, usePhase, useUneCount } from "../lib/cycle";
import { MAX_PLACES } from "../lib/draft";
import { formatEditionDate, formatParisHour, formatRemaining, plural } from "../lib/format";
import styles from "../components/Edition.module.css";

const TITLE = "La une citoyenne";
const DAY_TITLE = "La une de ce soir se compose maintenant";

/**
 * Accueil, en deux temps (voir lib/cycle.ts) :
 * - la journée (4 h – 17 h) pousse la composition : compte à rebours, ma une, puis la dernière une en entier ;
 * - le soir (17 h – 4 h) met la une publiée en avant, façon journal ; la une de demain reste ouverte, plus discrète.
 */
export default function HomePage() {
  const { data, isPending, isError, refetch, isFetching, dataUpdatedAt } = useCurrentEdition();
  const phase = usePhase(data, dataUpdatedAt);
  const edition = data?.edition ?? null;
  const evening = phase === "evening" && edition !== null;
  const h1 = usePageTitle(evening ? `${TITLE} du ${formatEditionDate(edition.date)}` : TITLE);
  const score = useMyScore(edition);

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
      <ReminderRow />
      {edition ? (
        <div className={styles.dayUne}>
          <EditionView edition={edition} score={score} titleLevel={2} />
        </div>
      ) : (
        <p className={styles.state}>La première une sera publiée à {formatParisHour(data.next_close_at)}.</p>
      )}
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

/** Journée : le rappel quotidien (s'il est réglé), ou la proposition d'en recevoir un. */
function ReminderRow() {
  const available = usePushAvailable();
  const prefs = usePushPrefs();
  const open = useOpenNotifications();
  if (!available) return null;
  const hour = prefs?.reminder_hour ?? null;
  return (
    <button type="button" className={styles.reminderRow} onClick={() => open("reminder")}>
      <BellIcon size={18} />
      <span>
        {hour !== null ? (
          <>
            Rappel à <strong>{hour} h</strong> si votre une n’est pas complète
          </>
        ) : (
          "Recevoir un rappel pour composer"
        )}
      </span>
      <span className={styles.reminderAction}>{hour !== null ? "Modifier" : "Choisir l’heure"}</span>
    </button>
  );
}

/** Le soir : la une de demain est déjà ouverte, mais en retrait. */
function Tomorrow({ nextCloseAt }: { nextCloseAt: string }) {
  const available = usePushAvailable();
  const prefs = usePushPrefs();
  const open = useOpenNotifications();
  return (
    <aside className={styles.tomorrow} aria-label="La une de demain">
      <p>
        La une de <strong>demain</strong> est déjà ouverte. Elle paraîtra à {formatParisHour(nextCloseAt)}.
      </p>
      <div className={styles.actions}>
        {available && !prefs?.publication && (
          <button type="button" className={styles.btnSecondary} onClick={() => open()}>
            <BellIcon size={18} /> Être prévenu à {formatParisHour(nextCloseAt)}
          </button>
        )}
        <Link to="/composer" className={available && !prefs?.publication ? undefined : styles.btnSecondary}>
          Composer celle de demain
        </Link>
        <Link to="/archives">Archives des unes</Link>
      </div>
    </aside>
  );
}
