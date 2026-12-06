import type { Ref } from "react";
import { Link } from "react-router-dom";
import type { Edition, EditionTopic } from "../api/types";
import type { MyScore } from "../lib/cycle";
import { formatEditionDate, formatEditionDay, formatParisHour, formatPercent, plural } from "../lib/format";
import { ChevronRight } from "./icons";
import { ShareButton } from "./ShareButton";
import { TopicImage } from "./TopicImage";
import styles from "./Edition.module.css";
import topic from "./Topic.module.css";

export const editionPath = (date: string) => `/une/${date}`;
export const editionUrl = (date: string) => `${window.location.origin}${editionPath(date)}`;
/** Page d'un sujet de la une : stable comme l'édition (rang figé). */
export const topicPath = (date: string, rank: number) => `/une/${date}/${rank}`;

/** « Jeudi 3 décembre 2026 » depuis une date d'édition. */
export const editionLongDay = (date: string) => `${formatEditionDay(date)} ${date.slice(0, 4)}`;

/** « 17 participants, dont 16 utilisateurs IA » (lien vers /ia), ou « 3 participants » sans IA. */
export function Participants({ total, ai }: { total: number; ai: number }) {
  return (
    <>
      {plural(total, "participant", "participants")}
      {ai > 0 && (
        <>
          , dont <Link to="/ia">{plural(ai, "utilisateur IA", "utilisateurs IA")}</Link>
        </>
      )}
    </>
  );
}

/** Pastille « dans votre une ». */
function Mine({ short = false }: { short?: boolean }) {
  return (
    <span className={styles.mine}>
      <span className={styles.dot} aria-hidden="true" />
      {short ? "dans la vôtre" : "dans votre une"}
    </span>
  );
}

function Bar({ proportion }: { proportion: number }) {
  return (
    <span className={styles.bar} aria-hidden="true">
      <span style={{ width: formatPercent(proportion).replace(" ", "") }} />
    </span>
  );
}

type Level = 2 | 3;

/** Sujet n° 1 : grande image, chapeau complet. */
function LeadTopic({ t, date, mine, level }: { t: EditionTopic; date: string; mine: boolean; level: Level }) {
  const Heading = level === 2 ? "h2" : "h3";
  const id = `edition-topic-${t.rank}`;
  const to = topicPath(date, t.rank);
  return (
    <article className={t.image_url ? `${styles.lead} ${styles.leadWithImage}` : styles.lead} aria-labelledby={id}>
      <TopicImage url={t.image_url} title={t.title} />
      <div className={styles.leadBody}>
        <div className={styles.leadKicker}>
          <span className={styles.leadRank}>
            <span aria-hidden="true">{t.rank}</span>
            <span className={topic.srOnly}>Sujet n° {t.rank}</span>
          </span>
          <span className={styles.leadShare}>
            <span>
              <strong>Dans {formatPercent(t.proportion)} des unes</strong>
              {mine && (
                <>
                  {" "}
                  · <Mine short />
                </>
              )}
            </span>
            <Bar proportion={t.proportion} />
          </span>
        </div>
        <Heading id={id} className={styles.leadTitle}>
          <Link to={to}>{t.title}</Link>
        </Heading>
        {t.summary && <p className={styles.leadSummary}>{t.summary}</p>}
        <Link to={to} className={styles.more}>
          {plural(t.source_count, "média", "médias")} · {plural(t.article_count, "article", "articles")}
          <ChevronRight size={16} />
        </Link>
      </div>
    </article>
  );
}

/** Sujets n° 2 à 10 : image pleine largeur, rang, titre, part des unes (et sa barre), chapeau complet. */
function TopicItem({ t, date, level, mine }: { t: EditionTopic; date: string; level: Level; mine: boolean }) {
  const id = `edition-topic-${date}-${t.rank}`;
  const Heading = level === 2 ? "h2" : "h3";
  return (
    <article className={styles.mini} aria-labelledby={id}>
      <div className={styles.miniImage}>
        <TopicImage url={t.image_url} title={t.title} />
      </div>
      <div className={styles.miniTop}>
        <span className={styles.miniRank}>
          <span aria-hidden="true">{t.rank}</span>
          <span className={topic.srOnly}>Sujet n° {t.rank}</span>
        </span>
        <div className={styles.miniText}>
          <Heading id={id} className={styles.miniTitle}>
            <Link to={topicPath(date, t.rank)}>{t.title}</Link>
          </Heading>
          <p className={styles.miniMeta}>
            <span>
              <strong>{formatPercent(t.proportion)}</strong> des unes · {plural(t.source_count, "média", "médias")}
            </span>
            {mine && <Mine short />}
          </p>
          <Bar proportion={t.proportion} />
        </div>
      </div>
      {t.summary && <p className={styles.miniSummary}>{t.summary}</p>}
    </article>
  );
}

/** « 4/10 de vos sujets sont à la une. » */
export function MyScoreBox({ score }: { score: MyScore }) {
  return (
    <div className={styles.score} data-testid="my-score">
      <span className={styles.scoreFigure} aria-hidden="true">
        {score.inUne}
        <span>/{score.total}</span>
      </span>
      <p>
        <strong>
          <span className={topic.srOnly}>
            {score.inUne} sur {score.total}{" "}
          </span>
          {score.inUne === 0
            ? "de vos sujets à la une : aucun cette fois."
            : score.inUne > 1
              ? "de vos sujets sont à la une."
              : "de vos sujets est à la une."}
        </strong>
        {score.inUne > 0 && <span className={styles.muted}> Ils portent un point orange.</span>}
      </p>
    </div>
  );
}

/**
 * Une publiée, présentée comme un journal : manchette (date, participants, partage), mon retour personnel,
 * le sujet n° 1 en grand, puis les autres, chacun avec son image pleine largeur, sa barre de soutien et son chapeau complet.
 * `titleLevel` : 1 quand la une est la page (titres des sujets en h2), 2 sous un autre titre (sujets en h3).
 */
export function EditionView({
  edition,
  h1Ref,
  score = null,
  titleLevel = 1,
}: {
  edition: Edition;
  h1Ref?: Ref<HTMLHeadingElement>;
  score?: MyScore | null;
  titleLevel?: 1 | 2;
}) {
  const [lead, ...rest] = edition.topics;
  const Title = titleLevel === 1 ? "h1" : "h2";
  const level: Level = titleLevel === 1 ? 2 : 3;
  const mine = (t: EditionTopic) => t.topic_id !== null && Boolean(score?.mine.has(t.topic_id));
  return (
    <div>
      <header className={styles.masthead}>
        <div className={styles.mastheadRow}>
          <Title ref={h1Ref} tabIndex={-1} className={styles.mastheadTitle}>
            <span className={styles.eyebrow}>La une citoyenne</span>
            <span className={styles.mastheadDate}>{editionLongDay(edition.date)}</span>
          </Title>
          <ShareButton url={editionUrl(edition.date)} title={`La une citoyenne du ${formatEditionDate(edition.date)}`} compact />
        </div>
        <p className={styles.mastheadFacts}>
          Choisie par <Participants total={edition.participants} ai={edition.ai_participants} /> · publiée à{" "}
          <time dateTime={edition.published_at}>{formatParisHour(edition.published_at)}</time>
        </p>
        {score && <MyScoreBox score={score} />}
      </header>

      {lead === undefined ? (
        <div className={styles.state}>
          <p>Personne n’a encore composé de une : cette édition ne contient aucun sujet.</p>
        </div>
      ) : (
        <ol className={styles.topics}>
          <li className={styles.leadItem}>
            <LeadTopic t={lead} date={edition.date} mine={mine(lead)} level={level} />
          </li>
          {rest.map((t) => (
            <li key={t.rank}>
              <TopicItem t={t} date={edition.date} mine={mine(t)} level={level} />
            </li>
          ))}
        </ol>
      )}
    </div>
  );
}
