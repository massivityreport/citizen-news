import { useId } from "react";
import { Modal } from "./Modal";
import { formatEditionDay, formatParisDateTime, plural } from "../lib/format";
import styles from "./composer.module.css";

/**
 * Brouillon de cet appareil contre une déjà enregistrée sur le compte, pour la même édition. Rien n'a été écrit :
 * le citoyen choisit. « Garder ma une enregistrée » supprime le brouillon ; « La remplacer » l'écrit à la place ;
 * « Fusionner » n'apparaît que si elle ajouterait quelque chose (places libres). Échap ou un clic hors de la fenêtre
 * reportent la décision : le brouillon reste, rien ne change.
 */
export function DraftDialog({
  editionDate,
  uneCount,
  lastAddedAt,
  draftCount,
  mergeable,
  busy,
  onKeep,
  onReplace,
  onMerge,
  onLater,
}: {
  editionDate: string | null;
  uneCount: number;
  lastAddedAt: string | null;
  draftCount: number;
  mergeable: number;
  busy: boolean;
  onKeep: () => void;
  onReplace: () => void;
  onMerge: () => void;
  onLater: () => void;
}) {
  const titleId = useId();
  const when = lastAddedAt ? formatParisDateTime(lastAddedAt) : "";
  return (
    <Modal titleId={titleId} onCancel={onLater}>
      <h2 id={titleId}>Deux versions de votre une</h2>
      <p className={styles.dialogText}>
        Votre compte a déjà une une pour l’édition{editionDate ? ` du ${formatEditionDay(editionDate)}` : ""}, et vous avez
        composé un brouillon sur cet appareil sans être connecté·e. Laquelle voulez-vous garder ?
      </p>
      <div className={styles.dialogActions} data-stack="true">
        <button type="button" className={styles.btn} disabled={busy} onClick={onKeep}>
          Garder ma une enregistrée ({plural(uneCount, "sujet", "sujets")}{when ? `, composée le ${when}` : ""})
        </button>
        <button type="button" className={styles.btn} disabled={busy || draftCount === 0} onClick={onReplace}>
          La remplacer par ce brouillon ({plural(draftCount, "sujet", "sujets")})
        </button>
        {mergeable > 0 && (
          <button type="button" className={`${styles.btn} ${styles.btnLight}`} disabled={busy} onClick={onMerge}>
            Fusionner (ajouter ce qui tient : {plural(mergeable, "sujet", "sujets")})
          </button>
        )}
      </div>
      <p className={styles.dialogText}>Le brouillon supprimé ne pourra pas être retrouvé.</p>
    </Modal>
  );
}
