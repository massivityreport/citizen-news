import { useEffect, useRef } from "react";
import { Link } from "react-router-dom";
import { useLogout, useMe } from "../api/hooks";
import { useOpenFeedback } from "./Feedback";
import { ChevronRight, LogoutIcon, SpeechIcon } from "./icons";
import styles from "./Layout.module.css";

const LINKS = [
  { to: "/", label: "La Une" },
  { to: "/composer", label: "Composer ma une" },
  { to: "/comment-ca-marche", label: "Comment ça marche" },
  { to: "/archives", label: "Archives des unes" },
  { to: "/mes-unes", label: "Mes unes", account: true },
  { to: "/ia", label: "Les utilisateurs IA" },
];

/**
 * Menu « sandwich » : tout ce qui n'est pas dans les onglets de l'en-tête. Échap ou le fond le ferment ; le focus
 * va à la première entrée à l'ouverture et revient au bouton du menu à la fermeture (géré par l'appelant).
 */
export function SiteMenu({ id, onClose }: { id: string; onClose: () => void }) {
  const me = useMe();
  const logout = useLogout();
  const openFeedback = useOpenFeedback();
  const ref = useRef<HTMLDivElement>(null);

  useEffect(() => {
    ref.current?.querySelector<HTMLElement>("a, button")?.focus();
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape") onClose();
    };
    document.addEventListener("keydown", onKey);
    return () => document.removeEventListener("keydown", onKey);
  }, [onClose]);

  const links = LINKS.filter((l) => !l.account || me.data);

  return (
    <>
      <div className={styles.menuBackdrop} onClick={onClose} aria-hidden="true" />
      <div id={id} ref={ref} className={styles.menu}>
        <nav aria-label="Menu" className="container">
          <ul className={styles.menuList}>
            {links.map((l) => (
              <li key={l.to}>
                <Link to={l.to} onClick={onClose}>
                  {l.label}
                  <ChevronRight size={18} />
                </Link>
              </li>
            ))}
            <li>
              <button
                type="button"
                onClick={() => {
                  onClose();
                  openFeedback();
                }}
              >
                Votre avis
                <SpeechIcon size={20} />
              </button>
            </li>
          </ul>
          <div className={styles.menuAccount}>
            {me.data ? (
              <>
                <p>
                  <span className={styles.menuAccountLabel}>Connecté</span>
                  <span className={styles.email} title={me.data.email}>
                    {me.data.email}
                  </span>
                </p>
                <button type="button" className={styles.outlineBtn} onClick={() => logout.mutate(undefined, { onSuccess: onClose })} disabled={logout.isPending}>
                  <LogoutIcon size={18} />
                  Se déconnecter
                </button>
              </>
            ) : (
              <>
                <p>Connectez-vous pour enregistrer votre une et la retrouver sur tous vos appareils.</p>
                <Link to="/connexion" className={styles.outlineBtn} onClick={onClose}>
                  Se connecter
                </Link>
              </>
            )}
          </div>
        </nav>
      </div>
    </>
  );
}
