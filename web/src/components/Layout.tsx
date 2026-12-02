import { useEffect } from "react";
import { Link, NavLink, Outlet, useLocation } from "react-router-dom";
import { AccountMenu } from "./AccountMenu";
import { useMe } from "../api/hooks";
import { FeedbackLink, FeedbackProvider, FeedbackTab } from "./Feedback";
import { journal } from "../lib/journal";
import styles from "./Layout.module.css";

const NAV = [
  { to: "/", label: "Accueil", end: true },
  { to: "/composer", label: "Composer", end: false },
  { to: "/archives", label: "Archives", end: false },
  { to: "/comment-ca-marche", label: "Comment ça marche", end: false },
];
// Connecté·e seulement : mes unes passées.
const MY_UNES = { to: "/mes-unes", label: "Mes unes", end: false };

export function Layout() {
  const { pathname } = useLocation();
  const me = useMe();
  const nav = me.data ? [...NAV.slice(0, 3), MY_UNES, ...NAV.slice(3)] : NAV;
  const showFixedCta = pathname !== "/composer";
  // Page ouverte : le chemin seul, sans paramètres (ils peuvent porter un jeton ou une recherche).
  useEffect(() => journal.record({ type: "page", page: pathname.slice(0, 500) }), [pathname]);

  return (
    <FeedbackProvider>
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
            <FeedbackLink />
            <AccountMenu />
          </div>
        </div>
        <nav aria-label="Navigation principale" className={`${styles.nav} container`}>
          <ul>
            {nav.map((item) => (
              <li key={item.to}>
                <NavLink to={item.to} end={item.end}>
                  {item.label}
                </NavLink>
              </li>
            ))}
          </ul>
        </nav>
      </header>
      <main id="contenu" tabIndex={-1} className={`${styles.main} container`}>
        <Outlet />
      </main>
      <footer className={`${styles.footer} container`}>
        <p>
          Citizen News — la une choisie par les citoyens. <Link to="/ia">Les utilisateurs IA</Link>
        </p>
      </footer>
      <FeedbackTab />
      {showFixedCta && (
        <Link to="/composer" className={styles.fixedCta} data-testid="fixed-cta">
          Composer ma une
        </Link>
      )}
    </div>
    </FeedbackProvider>
  );
}
