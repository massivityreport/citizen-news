import { useCallback, useEffect, useRef, useState } from "react";
import { Link, NavLink, Outlet, useLocation } from "react-router-dom";
import { useCurrentEdition } from "../api/hooks";
import { usePhase, useUneCount } from "../lib/cycle";
import { MAX_PLACES } from "../lib/draft";
import { formatRemaining } from "../lib/format";
import { journal } from "../lib/journal";
import { AccountButton } from "./AccountMenu";
import { FeedbackProvider, FeedbackTab } from "./Feedback";
import { NotificationsProvider } from "./Notifications";
import { CloseIcon, MenuIcon } from "./icons";
import { SiteMenu } from "./SiteMenu";
import { useCountdown } from "./useCountdown";
import styles from "./Layout.module.css";

const MENU_ID = "menu-principal";

export function Layout() {
  const { pathname } = useLocation();
  const current = useCurrentEdition();
  const phase = usePhase(current.data, current.dataUpdatedAt);
  const count = useUneCount(current.data?.next_close_at);
  const [menuOpen, setMenuOpen] = useState(false);
  const menuButton = useRef<HTMLButtonElement>(null);
  // Page ouverte : le chemin seul, sans paramètres (ils peuvent porter un jeton ou une recherche).
  useEffect(() => journal.record({ type: "page", page: pathname.slice(0, 500) }), [pathname]);

  const closeMenu = useCallback(() => {
    setMenuOpen(false);
    menuButton.current?.focus();
  }, []);

  // Le badge « 3/10 » : dans la journée, ou dès qu'une une est commencée.
  const badge = count !== null && (phase === "day" || count > 0) ? count : null;

  return (
    <FeedbackProvider>
      <NotificationsProvider>
      <div className={styles.shell}>
        <a className={styles.skip} href="#contenu">
          Aller au contenu
        </a>
        <header className={styles.header}>
          <div className={`${styles.bar} container`}>
            <Link to="/" className={styles.brand}>
              Citizen News
            </Link>
            <div className={styles.barActions}>
              <AccountButton />
              <button
                ref={menuButton}
                type="button"
                className={styles.iconBtn}
                aria-expanded={menuOpen}
                aria-controls={MENU_ID}
                aria-label={menuOpen ? "Fermer le menu" : "Ouvrir le menu"}
                onClick={() => (menuOpen ? closeMenu() : setMenuOpen(true))}
              >
                {menuOpen ? <CloseIcon size={24} /> : <MenuIcon size={24} />}
              </button>
            </div>
          </div>
          <nav aria-label="Navigation principale" className={`${styles.tabs} container`}>
            <ul>
              <li>
                <NavLink to="/" end>
                  La Une
                </NavLink>
              </li>
              <li>
                <NavLink to="/composer">
                  Composer
                  {badge !== null && (
                    <span className={styles.badge} data-testid="une-badge">
                      <span aria-hidden="true">
                        {badge}/{MAX_PLACES}
                      </span>
                      <span className={styles.srOnly}>
                        {" "}
                        (ma une : {badge} sujet{badge > 1 ? "s" : ""} sur {MAX_PLACES})
                      </span>
                    </span>
                  )}
                </NavLink>
              </li>
              <li>
                <NavLink to="/comment-ca-marche">Comment ça marche</NavLink>
              </li>
            </ul>
          </nav>
          {menuOpen && <SiteMenu id={MENU_ID} onClose={closeMenu} />}
        </header>
        <main id="contenu" tabIndex={-1} className={`${styles.main} container`}>
          <Outlet />
        </main>
        <footer className={`${styles.footer} container`}>
          <p>
            Citizen News — la une choisie par les citoyens. <Link to="/archives">Archives</Link> ·{" "}
            <Link to="/ia">Les utilisateurs IA</Link>
          </p>
        </footer>
        <FeedbackTab />
        {phase === "day" && pathname !== "/composer" && current.data && (
          <DayBar nextCloseAt={current.data.next_close_at} serverTime={current.data.server_time} receivedAt={current.dataUpdatedAt} count={count} />
        )}
      </div>
      </NotificationsProvider>
    </FeedbackProvider>
  );
}

/** Barre fixe de la journée (téléphone) : temps restant, ma une, accès à la composition. */
function DayBar({ nextCloseAt, serverTime, receivedAt, count }: { nextCloseAt: string; serverTime: string; receivedAt: number; count: number | null }) {
  const remaining = useCountdown(nextCloseAt, serverTime, receivedAt);
  const left = remaining !== null && remaining > 0 ? formatRemaining(remaining, true) : null;
  return (
    <Link to="/composer" className={styles.dayBar} data-testid="fixed-cta">
      <span className={styles.dayBarInfo}>
        {left && <strong>{left}</strong>}
        {left && count !== null && " · "}
        {count !== null && `votre une ${count}/${MAX_PLACES}`}
      </span>
      <span className={styles.dayBarCta}>Composer ma une</span>
    </Link>
  );
}
