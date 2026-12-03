import { Link } from "react-router-dom";
import { useLogout, useMe } from "../api/hooks";
import { LogoutIcon, UserIcon } from "./icons";
import styles from "./Layout.module.css";

/** Icône de l'en-tête : se connecter, ou se déconnecter (l'adresse du compte est dans le libellé et le menu). */
export function AccountButton() {
  const me = useMe();
  const logout = useLogout();

  if (me.isPending) return <span className={styles.iconBtn} aria-busy="true" />;

  if (me.data) {
    const label = `Se déconnecter (${me.data.email})`;
    return (
      <button type="button" className={styles.iconBtn} onClick={() => logout.mutate()} disabled={logout.isPending} aria-label={label}>
        <LogoutIcon />
      </button>
    );
  }

  return (
    <Link to="/connexion" className={styles.iconBtn} aria-label="Se connecter">
      <UserIcon />
    </Link>
  );
}
