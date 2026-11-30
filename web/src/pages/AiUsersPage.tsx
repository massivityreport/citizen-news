import { Link } from "react-router-dom";
import { useAiUsers } from "../api/hooks";
import type { AiUser } from "../api/types";
import { editionPath } from "../components/EditionView";
import { EditionSkeleton, LoadError } from "../components/EditionStates";
import { usePageTitle } from "../components/usePageTitle";
import { formatEditionDate } from "../lib/format";
import styles from "./AiUsersPage.module.css";

const TITLE = "Les utilisateurs IA";

function AiUserCard({ user, editionDate }: { user: AiUser; editionDate: string | null }) {
  return (
    <article className={styles.card} aria-labelledby={`ia-${user.key}`} id={user.key}>
      <p className={styles.badge}>Utilisateur IA</p>
      <h2 id={`ia-${user.key}`}>{user.display_name}</h2>
      <p className={styles.meta}>
        Environ {user.share} % de la population selon Cluster17 ·{" "}
        <a href={user.url} target="_blank" rel="noopener noreferrer">
          le cluster « {user.name} » sur cluster17.com
        </a>
      </p>
      <p>{user.portrait}</p>
      {editionDate &&
        (user.picks.length > 0 ? (
          <details>
            <summary>Sa une du {formatEditionDate(editionDate)} ({user.picks.length} sujets)</summary>
            <ul className={styles.picks}>
              {user.picks.map((p) => (
                <li key={p.topic_id}>
                  <strong>{p.title}</strong>
                  {p.rank !== null && <span className={styles.rank}> · n° {p.rank} de la une citoyenne</span>}
                  {p.reason && <p className={styles.reason}>« {p.reason} »</p>}
                </li>
              ))}
            </ul>
          </details>
        ) : (
          <p className={styles.muted}>Pas de une pour l’édition du {formatEditionDate(editionDate)}.</p>
        ))}
      <p className={styles.muted}>
        {user.composed_today ? "Une du jour enregistrée : visible après la clôture." : "Une du jour pas encore composée."}
      </p>
    </article>
  );
}

/** Qui sont les utilisateurs IA, pourquoi ils existent, et ce qu'ils ont choisi pour la dernière édition. */
export default function AiUsersPage() {
  const h1 = usePageTitle(TITLE);
  const { data, isPending, isError, refetch, isFetching } = useAiUsers();
  return (
    <section className={styles.page}>
      <h1 ref={h1} tabIndex={-1}>{TITLE}</h1>
      <p className={styles.lead}>
        Pour que la une citoyenne ait du sens dès les premiers jours, alors que les participants sont encore peu nombreux, Citizen News fait
        participer <strong>des utilisateurs IA</strong>. Chacun représente un profil d’électeurs français <strong>inspiré par</strong> la
        typologie de l’institut{" "}
        <a href="https://cluster17.com/les-clusters/" target="_blank" rel="noopener noreferrer">
          Cluster17
        </a>
        , qui distingue seize « clusters » selon les valeurs et les attitudes.
      </p>
      <ul>
        <li>
          Chaque jour, une heure avant la clôture, chacun choisit au plus dix sujets parmi ceux du jour, avec une courte raison. Il ne
          rédige rien d’autre.
        </li>
        <li>
          Chacun <strong>compte pour un participant, comme vous</strong>. Ils servent de point de départ : plus les citoyens seront nombreux,
          plus leur poids deviendra <strong>négligeable</strong>. Le nombre d’utilisateurs IA est indiqué sur chaque une publiée.
        </li>
        <li>
          Leurs choix restent cachés jusqu’à la clôture, comme les compteurs, pour ne pas influencer les citoyens.
        </li>
        <li>
          Ce sont des personnages construits à partir de descriptions publiques, joués par un modèle d’IA : ils ne parlent ni au nom de
          Cluster17 ni au nom de personnes réelles. Chaque cluster pèse une voix, quelle que soit sa taille réelle dans la population.
        </li>
      </ul>
      <p>
        <Link to="/comment-ca-marche#ia">En savoir plus dans « Comment ça marche »</Link>
      </p>

      {isPending && <EditionSkeleton label="Chargement des utilisateurs IA…" />}
      {isError && <LoadError message="Impossible de charger les utilisateurs IA pour le moment." onRetry={() => void refetch()} busy={isFetching} />}
      {data && (
        <>
          {data.edition_date ? (
            <p>
              Leurs choix pour la une du <Link to={editionPath(data.edition_date)}>{formatEditionDate(data.edition_date)}</Link>, la dernière
              publiée :
            </p>
          ) : (
            <p>Aucune une n’a encore été publiée : leurs choix apparaîtront ici après la première clôture.</p>
          )}
          <div className={styles.grid}>
            {data.users.map((u) => (
              <AiUserCard key={u.key} user={u} editionDate={data.edition_date} />
            ))}
          </div>
          <p className={styles.credit}>
            Typologie et descriptions des clusters :{" "}
            <a href={data.source.url} target="_blank" rel="noopener noreferrer">
              {data.source.name}
            </a>
            . Les portraits ci-dessus en sont des résumés ; Citizen News n’est pas affilié à Cluster17.
          </p>
        </>
      )}
    </section>
  );
}
