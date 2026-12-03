import { useState } from "react";
import { Link, useParams } from "react-router-dom";
import { ApiError } from "../api/client";
import { useEdition, useTopicArticles } from "../api/hooks";
import type { Source } from "../api/types";
import { editionPath, topicPath } from "../components/EditionView";
import { EditionSkeleton, LoadError } from "../components/EditionStates";
import { ChevronLeft, ChevronRight, ExternalIcon } from "../components/icons";
import { ShareButton } from "../components/ShareButton";
import { TopicImage } from "../components/TopicImage";
import { usePageTitle } from "../components/usePageTitle";
import { useMyScore } from "../lib/cycle";
import { EDITION_DATE_RE, formatDate, formatEditionShort, formatFull, formatPercent, plural, safeHref } from "../lib/format";
import edition from "../components/Edition.module.css";
import topic from "../components/Topic.module.css";
import styles from "./TopicPage.module.css";

/** Articles affichés d'abord ; le reste sur demande. */
const FIRST = 20;

/**
 * Page d'un sujet d'une une publiée (/une/AAAA-MM-JJ/rang) : tout ce que la une sait du sujet (figé à la
 * publication) et TOUS ses articles (sujet vivant : la liste peut s'être enrichie depuis). Sujet supprimé depuis :
 * les sources figées de l'édition (un article par média).
 */
export default function TopicPage() {
  const { date = "", rank: rankParam = "" } = useParams();
  const rank = Number(rankParam);
  const validDate = EDITION_DATE_RE.test(date);
  const ed = useEdition(date, validDate);
  const t = ed.data?.topics.find((x) => x.rank === rank);
  const articles = useTopicArticles(t?.topic_id ?? null);
  const score = useMyScore(ed.data);
  const [showAll, setShowAll] = useState(false);
  const notFound = !validDate || (ed.error instanceof ApiError && ed.error.status === 404) || (ed.data !== undefined && !t);
  const h1 = usePageTitle(t ? t.title : notFound ? "Sujet introuvable" : "Sujet de la une");

  if (notFound)
    return (
      <section>
        <h1 ref={h1} tabIndex={-1}>
          Sujet introuvable
        </h1>
        <div className={edition.state}>
          <p>Ce sujet n’est pas dans la une de cette date.</p>
          <p>
            <Link to={validDate ? editionPath(date) : "/archives"}>Voir la une</Link> · <Link to="/">Retour à l’accueil</Link>
          </p>
        </div>
      </section>
    );
  if (ed.isError) return <LoadError message="Impossible de charger ce sujet pour le moment." onRetry={() => void ed.refetch()} busy={ed.isFetching} />;
  if (!t || !ed.data) return <EditionSkeleton label="Chargement du sujet…" />;

  // Sujet vivant : tous ses articles ; sinon (supprimé, ou en attendant) les sources figées.
  const live = articles.data?.articles;
  const gone = articles.error instanceof ApiError && articles.error.status === 404;
  const list: Source[] = live ?? t.sources;
  const shown = showAll ? list : list.slice(0, FIRST);
  const mine = t.topic_id !== null && Boolean(score?.mine.has(t.topic_id));
  const topics = ed.data.topics;
  const next = topics.find((x) => x.rank === rank + 1);
  const prev = topics.find((x) => x.rank === rank - 1);
  const url = `${window.location.origin}${topicPath(date, rank)}`;

  return (
    <article className={styles.page} aria-labelledby="topic-title">
      <div className={styles.topBar}>
        <Link to={editionPath(date)} className={styles.back}>
          <ChevronLeft size={16} />
          La une du {formatEditionShort(date)}
        </Link>
        <ShareButton url={url} title={t.title} label="Partager ce sujet" compact />
      </div>

      <div className={styles.head}>
        <TopicImage url={t.image_url} title={t.title} />
        <div className={styles.headBody}>
          <div className={styles.kicker}>
            <span className={styles.rank}>
              <span aria-hidden="true">{t.rank}</span>
              <span className={topic.srOnly}>Sujet n° {t.rank} de la une</span>
            </span>
            <span className={styles.share}>
              <strong>
                Dans {formatPercent(t.proportion)} des unes · {plural(t.approvals, "une", "unes")} sur {ed.data.participants}
              </strong>
              <span className={edition.bar} aria-hidden="true">
                <span style={{ width: formatPercent(t.proportion).replace(" ", "") }} />
              </span>
            </span>
          </div>
          <h1 id="topic-title" ref={h1} tabIndex={-1} className={styles.title}>
            {t.title}
          </h1>
          {t.summary && <p className={styles.summary}>{t.summary}</p>}
          <dl className={styles.facts}>
            <div>
              <dt>Médias</dt>
              <dd>{t.source_count}</dd>
            </div>
            <div>
              <dt>Articles</dt>
              <dd>{live ? live.length : t.article_count}</dd>
            </div>
            <div>
              <dt>Une du</dt>
              <dd>{formatEditionShort(date)}</dd>
            </div>
          </dl>
          {mine && (
            <p className={styles.mine}>
              <span className={edition.dot} aria-hidden="true" />
              Vous l’aviez mis dans votre une
            </p>
          )}
        </div>
      </div>

      <section aria-labelledby="topic-articles" className={styles.articles}>
        <div className={edition.sectionHead}>
          <h2 id="topic-articles">
            {live ? `Les ${plural(list.length, "article", "articles")}, du plus récent au plus ancien` : "Les sources"}
          </h2>
        </div>
        {!live && !gone && articles.isPending && t.topic_id !== null && (
          <p role="status" className={topic.srOnly}>
            Chargement des articles…
          </p>
        )}
        {gone && <p className={edition.muted}>Ce sujet a été retiré depuis : voici les sources figées à la publication, une par média.</p>}
        <ul className={styles.list}>
          {shown.map((s, i) => (
            <li key={`${i}-${s.url}`}>
              <ArticleLink source={s} />
            </li>
          ))}
        </ul>
        {!showAll && list.length > FIRST && (
          <button type="button" className={styles.moreBtn} onClick={() => setShowAll(true)}>
            Afficher {plural(list.length - FIRST, "autre article", "autres articles")}
          </button>
        )}
      </section>

      <nav aria-label="Sujets de la une" className={styles.pager}>
        {prev ? (
          <Link to={topicPath(date, prev.rank)} className={styles.pagerPrev}>
            <span className={styles.pagerLabel}>
              <ChevronLeft size={14} />
              Sujet n° {prev.rank}
            </span>
            <span className={styles.pagerTitle}>{prev.title}</span>
          </Link>
        ) : (
          <span />
        )}
        {next && (
          <Link to={topicPath(date, next.rank)} className={styles.pagerNext}>
            <span className={styles.pagerLabel}>
              Sujet n° {next.rank}
              <ChevronRight size={14} />
            </span>
            <span className={styles.pagerTitle}>{next.title}</span>
          </Link>
        )}
      </nav>
    </article>
  );
}

function ArticleLink({ source }: { source: Source }) {
  const href = safeHref(source.url);
  const when = formatDate(source.published_at);
  const meta = (
    <span className={styles.articleMeta}>
      <strong>{source.name}</strong>
      {when && (
        <>
          {" · "}
          <time dateTime={source.published_at ?? undefined} title={source.published_at ? formatFull(source.published_at) : undefined}>
            {when}
          </time>
        </>
      )}
    </span>
  );
  const title = <span className={styles.articleTitle}>{source.title || source.name}</span>;
  if (!href)
    return (
      <div className={styles.article}>
        <span className={styles.articleText}>
          {meta}
          {title}
        </span>
      </div>
    );
  return (
    <a href={href} target="_blank" rel="noopener noreferrer" className={styles.article}>
      <span className={styles.articleText}>
        {meta}
        {title}
        <span className={topic.srOnly}> (nouvel onglet)</span>
      </span>
      <ExternalIcon size={16} />
    </a>
  );
}
