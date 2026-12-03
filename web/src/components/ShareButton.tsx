import { useEffect, useState } from "react";
import { ShareIcon } from "./icons";
import styles from "./Edition.module.css";

type Feedback = "copied" | "shared" | "failed" | null;

/**
 * Web Share API si disponible, sinon copie du lien dans le presse-papiers ; retour visuel et vocal (role="status").
 * `compact` : bouton rond à icône (manchette), le libellé reste lu par les lecteurs d'écran.
 */
export function ShareButton({ url, title, label = "Partager cette une", compact = false }: { url: string; title: string; label?: string; compact?: boolean }) {
  const [feedback, setFeedback] = useState<Feedback>(null);

  useEffect(() => {
    if (!feedback) return;
    const t = setTimeout(() => setFeedback(null), 4000);
    return () => clearTimeout(t);
  }, [feedback]);

  async function share() {
    if (typeof navigator.share === "function") {
      try {
        await navigator.share({ title, url });
        setFeedback("shared");
        return;
      } catch (e) {
        if (e instanceof DOMException && e.name === "AbortError") return; // annulé par le lecteur
        // autre erreur : on retombe sur la copie
      }
    }
    try {
      await navigator.clipboard.writeText(url);
      setFeedback("copied");
    } catch {
      setFeedback("failed");
    }
  }

  return (
    <span className={compact ? styles.shareCompact : styles.share}>
      {compact ? (
        <button type="button" className={styles.roundBtn} onClick={() => void share()} aria-label={label} title={label}>
          <ShareIcon size={20} />
        </button>
      ) : (
        <button type="button" className={styles.btnSecondary} onClick={() => void share()}>
          {label}
        </button>
      )}
      <span role="status" className={styles.shareFeedback}>
        {feedback === "copied" && "Lien copié ✓"}
        {feedback === "shared" && "Merci d’avoir partagé ✓"}
        {feedback === "failed" && `Copie impossible : copiez ce lien à la main — ${url}`}
      </span>
    </span>
  );
}
