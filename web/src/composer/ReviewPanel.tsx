import { useId, useState, type FormEvent } from "react";
import { Link } from "react-router-dom";
import { api, ApiError } from "../api/client";
import type { TopicCard } from "../api/types";
import { SourceList } from "../components/SourceList";
import { TopicImage } from "../components/TopicImage";
import edition from "../components/Edition.module.css";
import topic from "../components/Topic.module.css";
import { MAX_PLACES } from "../lib/draft";
import { formatHour, plural } from "../lib/format";
import { Modal } from "./Modal";
import styles from "./composer.module.css";

const EMAIL_RE = /^[^\s@]+@[^\s@]+\.[^\s@]+$/;

/**
 * « Revoir et valider » : la une présentée comme la une publiée (grande image, titre, résumé, médias), retrait, remplacement, et enregistrement (compte).
 * Avec un compte, la une est déjà enregistrée à chaque changement : « Valider » confirme qu'elle comptera telle quelle,
 * même incomplète (une fenêtre le rappelle sous 10 sujets). Une une modifiée après validation n'est plus « validée ».
 */
export function ReviewPanel({
  ids,
  topics,
  signedIn,
  closed,
  closesAt,
  onRemove,
  onReplace,
  onBack,
}: {
  ids: number[];
  topics: Map<number, TopicCard>;
  signedIn: boolean;
  closed: boolean;
  closesAt: string | null;
  onRemove: (id: number) => void;
  onReplace: (id: number, place: number) => void;
  onBack: () => void;
}) {
  return (
    <section aria-labelledby="revoir-titre" className={styles.page}>
      <h2 id="revoir-titre">Revoir et valider</h2>
      <button type="button" className={`${styles.btn} ${styles.btnLight} ${styles.review}`} onClick={onBack}>
        ‹ Retour aux sujets
      </button>
      <p>
        {ids.length}/{MAX_PLACES} sujets dans votre une, sans ordre : ils ont tous le même poids.
        {ids.length < MAX_PLACES && " Vous pouvez la compléter."}
      </p>
      <ol className={styles.reviewList}>
        {Array.from({ length: MAX_PLACES }, (_, i) => {
          const id = ids[i];
          if (id === undefined)
            return (
              <li key={`libre-${i}`} className={styles.item} data-free="true">
                Place {i + 1} : Place libre
              </li>
            );
          const t = topics.get(id);
          return (
            <li key={`place-${id}`} className={`${topic.card} ${styles.reviewCard}`}>
              {t && <TopicImage key={id} url={t.image_url} title={t.title} />}
              <p className={edition.rank} aria-hidden="true">
                #{i + 1}
              </p>
              <h3>
                <span className={topic.srOnly}>Place {i + 1} : </span>
                {t ? t.title : "Ce sujet n’est plus au bassin du jour"}
              </h3>
              {t?.summary && <p className={topic.summary}>{t.summary}</p>}
              {t && (
                <p className={topic.meta}>
                  {plural(t.source_count, "média", "médias")} · {plural(t.article_count, "article", "articles")}
                </p>
              )}
              {t && <SourceList sources={t.sources} headingLevel="h4" />}
              {!closed && (
                <div className={styles.itemActions}>
                  <button type="button" className={`${styles.btn} ${styles.btnLight}`} onClick={() => onRemove(id)} aria-label={`Retirer ${t?.title ?? `la place ${i + 1}`}`}>
                    Retirer
                  </button>
                  <button type="button" className={`${styles.btn} ${styles.btnLight}`} onClick={() => onReplace(id, i + 1)} aria-label={`Remplacer ${t?.title ?? `la place ${i + 1}`}`}>
                    Remplacer
                  </button>
                </div>
              )}
            </li>
          );
        })}
      </ol>
      {closed ? (
        <p role="status" className={styles.notice}>
          La clôture est passée : votre une est en lecture seule. La prochaine une repart vide.
        </p>
      ) : signedIn ? (
        <Validate ids={ids} closesAt={closesAt} onComplete={onBack} />
      ) : (
        <SaveByEmail ids={ids} />
      )}
    </section>
  );
}

function Validate({ ids, closesAt, onComplete }: { ids: number[]; closesAt: string | null; onComplete: () => void }) {
  const titleId = useId();
  const [validated, setValidated] = useState<string | null>(null);
  const [confirming, setConfirming] = useState(false);
  const key = ids.join(",");
  const n = ids.length;
  const topics = `${n} sujet${n > 1 ? "s" : ""}`;
  const hour = closesAt ? formatHour(closesAt) : "la clôture";

  return (
    <>
      <div className={styles.notice} role="status">
        <p className={styles.noticeText}>
          {validated === key
            ? `Une validée : elle comptera avec ses ${topics} à ${hour}. Vous pouvez encore la modifier jusque-là.`
            : `Votre une est enregistrée, modifiable jusqu’à ${hour}.`}{" "}
          <Link to="/comment-ca-marche">Comment ça marche ?</Link>
        </p>
      </div>
      {validated !== key && (
        <button
          type="button"
          className={`${styles.btn} ${styles.review}`}
          disabled={n === 0}
          onClick={() => (n < MAX_PLACES ? setConfirming(true) : setValidated(key))}
        >
          Valider ma une ({n}/{MAX_PLACES})
        </button>
      )}
      {n === 0 && <p className={styles.help}>Ajoutez au moins un sujet pour valider votre une.</p>}
      {confirming && (
        <Modal titleId={titleId} onCancel={() => setConfirming(false)}>
          <h2 id={titleId}>Valider une une incomplète ?</h2>
          <p className={styles.dialogText}>
            Votre une compte {topics} sur {MAX_PLACES}. Elle comptera telle quelle à {hour} : les places libres ne donnent de voix à
            aucun sujet. Vous pourrez encore la compléter jusque-là.
          </p>
          <div className={styles.dialogActions}>
            <button
              type="button"
              className={styles.btn}
              onClick={() => {
                setValidated(key);
                setConfirming(false);
              }}
            >
              Valider avec {topics}
            </button>
            <button type="button" className={`${styles.btn} ${styles.btnLight}`} onClick={onComplete}>
              Compléter ma une
            </button>
          </div>
        </Modal>
      )}
    </>
  );
}

function SaveByEmail({ ids }: { ids: number[] }) {
  const [email, setEmail] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [sent, setSent] = useState(false);
  const [sending, setSending] = useState(false);

  async function submit(ev: FormEvent) {
    ev.preventDefault();
    if (sending) return;
    const value = email.trim();
    if (!EMAIL_RE.test(value)) {
      setError("Saisissez une adresse e-mail valide, par exemple prenom.nom@exemple.fr.");
      return;
    }
    setError(null);
    setSending(true);
    try {
      await api.magicLink(value, ids.length > 0 ? { topic_ids: ids } : undefined);
      setSent(true);
    } catch (e) {
      setError(
        e instanceof ApiError && e.isRateLimited
          ? "Trop de demandes : patientez un instant avant de réessayer."
          : "Le lien n’a pas pu être envoyé pour le moment. Réessayez dans un instant.",
      );
    } finally {
      setSending(false);
    }
  }

  if (sent)
    return (
      <p role="status" className={styles.notice}>
        Un lien vous a été envoyé : ouvrez-le (même dans un autre navigateur, votre brouillon est joint).
      </p>
    );

  return (
    <form onSubmit={(e) => void submit(e)} noValidate className={styles.form} aria-labelledby="enregistrer-titre">
      <h3 id="enregistrer-titre">Enregistrer ma une</h3>
      <p>
        Pour que votre une compte, enregistrez-la avec votre e-mail.
        {ids.length < MAX_PLACES && " Même incomplète, elle comptera."}
      </p>
      <label htmlFor="composer-email">Adresse e-mail</label>
      <input
        id="composer-email"
        type="email"
        autoComplete="email"
        inputMode="email"
        value={email}
        onChange={(e) => setEmail(e.target.value)}
        aria-invalid={error ? true : undefined}
        aria-describedby={error ? "composer-email-erreur" : undefined}
      />
      {error && (
        <p id="composer-email-erreur" role="alert" className={styles.error}>
          {error}
        </p>
      )}
      <button type="submit" className={styles.btn} disabled={sending}>
        {sending ? "Envoi…" : "Recevoir un lien"}
      </button>
    </form>
  );
}
