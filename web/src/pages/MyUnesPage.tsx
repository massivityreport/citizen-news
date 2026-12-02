import { Link } from "react-router-dom";
import { useMe, useMyUnes } from "../api/hooks";
import type { ArchivedUne } from "../api/types";
import { editionPath } from "../components/EditionView";
import { EditionSkeleton, LoadError } from "../components/EditionStates";
import { usePageTitle } from "../components/usePageTitle";
import { formatEditionDay, plural } from "../lib/format";
import styles from "../components/Edition.module.css";

const TITLE = "Mes unes";

/** Mes unes des éditions closes : mes sujets, et pour chacun s'il est entré dans la une citoyenne (et à quel rang). */
export default function MyUnesPage() {
  const h1 = usePageTitle(TITLE);
  const me = useMe();
  const unes = useMyUnes(Boolean(me.data));
  const items = unes.data?.pages.flatMap((p) => p.items) ?? [];

  let body;
  if (me.isPending) body = <p role="status">Chargement…</p>;
  else if (!me.data)
    body = (
      <div className={styles.state}>
        <p>Connectez-vous pour retrouver les unes que vous avez composées.</p>
        <p>
          <Link to="/connexion" state={{ from: "/mes-unes" }}>
            Se connecter
          </Link>
        </p>
      </div>
    );
  else if (unes.isPending) body = <EditionSkeleton label="Chargement de vos unes…" />;
  else if (unes.isError && items.length === 0)
    body = <LoadError message="Impossible de charger vos unes pour le moment." onRetry={() => void unes.refetch()} busy={unes.isFetching} />;
  else if (items.length === 0)
    body = (
      <div className={styles.state}>
        <p>Vous n’avez pas encore de une archivée : elles apparaissent ici après chaque clôture, à 17 h.</p>
        <p>
          <Link to="/composer">Composer ma une</Link>
        </p>
      </div>
    );
  else
    body = (
      <>
        <ul className={styles.archives}>
          {items.map((u) => (
            <MyUne key={u.edition_date} une={u} />
          ))}
        </ul>
        {unes.hasNextPage && (
          <p>
            <button type="button" onClick={() => void unes.fetchNextPage()} disabled={unes.isFetchingNextPage}>
              {unes.isFetchingNextPage ? "Chargement…" : "Voir les unes plus anciennes"}
            </button>
          </p>
        )}
        {unes.isFetchNextPageError && <p role="alert">Les unes plus anciennes n’ont pas pu être chargées. Réessayez.</p>}
      </>
    );

  return (
    <section>
      <h1 ref={h1} tabIndex={-1}>
        {TITLE}
      </h1>
      <p className={styles.facts}>
        Les unes que vous avez composées, de la plus récente à la plus ancienne. Celle de l’édition en cours est sur la page{" "}
        <Link to="/composer">Composer</Link>.
      </p>
      {body}
    </section>
  );
}

function MyUne({ une }: { une: ArchivedUne }) {
  const kept = une.topics.filter((t) => t.rank !== null).length;
  return (
    <li>
      <h2 className={styles.myUneTitle}>
        {une.published ? (
          <Link to={editionPath(une.edition_date)}>Édition du {formatEditionDay(une.edition_date)}</Link>
        ) : (
          <>Édition du {formatEditionDay(une.edition_date)}</>
        )}
      </h2>
      <p>
        {une.published
          ? `${plural(kept, "de vos sujets est entré", "de vos sujets sont entrés")} dans la une citoyenne, sur ${une.topics.length}.`
          : "Clôturée, en cours de publication."}
      </p>
      <ol className={styles.myUneTopics}>
        {une.topics.map((t) => (
          <li key={t.topic_id}>
            {t.title}
            {t.rank !== null && <strong className={styles.myUneRank}> — n° {t.rank} de la une citoyenne</strong>}
          </li>
        ))}
      </ol>
    </li>
  );
}
