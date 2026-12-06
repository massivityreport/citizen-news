import { createContext, useCallback, useContext, useEffect, useId, useRef, useState, useSyncExternalStore, type ReactNode } from "react";
import { useQuery } from "@tanstack/react-query";
import { api } from "../api/client";
import { useMe } from "../api/hooks";
import { disablePush, enablePush, PushDenied, pushStore, pushSupport, syncPush } from "../lib/push";
import { BellIcon } from "./icons";
import styles from "./Notifications.module.css";

type Opener = (focus?: "reminder") => void;
const OpenContext = createContext<Opener>(() => {});

export const pushConfigKey = ["push", "config"] as const;

export function usePushConfig() {
  return useQuery({ queryKey: pushConfigKey, queryFn: api.pushConfig, staleTime: 60 * 60_000, retry: false });
}

/** Préférences de ce navigateur (null : pas abonné). */
export function usePushPrefs() {
  return useSyncExternalStore(pushStore.subscribe, pushStore.get);
}

/** Les notifications ont-elles un sens ici ? (serveur configuré, navigateur capable ou iPhone à installer) */
export function usePushAvailable(): boolean {
  const config = usePushConfig();
  return Boolean(config.data?.enabled) && pushSupport() !== "unsupported";
}

export function useOpenNotifications(): Opener {
  return useContext(OpenContext);
}

/** Fournit l'ouverture du réglage des notifications (menu, accueil) et réaligne l'abonnement au changement de compte. */
export function NotificationsProvider({ children }: { children: ReactNode }) {
  const [open, setOpen] = useState<null | { focus?: "reminder" }>(null);
  const me = useMe();
  const email = me.data?.email ?? null;
  useEffect(() => {
    if (me.isPending) return;
    void syncPush().catch(() => {
      /* réseau : on réessaiera à la prochaine visite */
    });
  }, [email, me.isPending]);
  const openSheet = useCallback<Opener>((focus) => setOpen({ focus }), []);
  return (
    <OpenContext.Provider value={openSheet}>
      {children}
      {open && <NotificationsSheet focus={open.focus} onClose={() => setOpen(null)} />}
    </OpenContext.Provider>
  );
}

const HOURS_LABEL = (h: number) => `${h} h`;

function NotificationsSheet({ focus, onClose }: { focus?: "reminder"; onClose: () => void }) {
  const config = usePushConfig();
  const prefs = usePushPrefs();
  const support = pushSupport();
  const [publication, setPublication] = useState(prefs?.publication ?? true);
  const [reminder, setReminder] = useState<number | null>(prefs ? prefs.reminder_hour : focus === "reminder" ? 12 : null);
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState<{ kind: "ok" | "error"; text: string } | null>(null);
  const titleId = useId();
  const ref = useRef<HTMLDivElement>(null);
  const hours = config.data?.reminder_hours ?? [9, 12, 16];

  useEffect(() => {
    const previous = document.activeElement;
    ref.current?.querySelector<HTMLElement>("button")?.focus();
    return () => {
      if (previous instanceof HTMLElement) previous.focus();
    };
  }, []);

  function onKeyDown(e: React.KeyboardEvent) {
    if (e.key === "Escape") return onClose();
    if (e.key !== "Tab") return;
    const items = ref.current?.querySelectorAll<HTMLElement>("button:not([disabled])");
    if (!items?.length) return;
    const first = items[0];
    const last = items[items.length - 1];
    if (e.shiftKey && document.activeElement === first) {
      e.preventDefault();
      last.focus();
    } else if (!e.shiftKey && document.activeElement === last) {
      e.preventDefault();
      first.focus();
    }
  }

  async function save() {
    const key = config.data?.public_key;
    if (!key) return;
    setBusy(true);
    setMessage(null);
    try {
      const saved = await enablePush(key, { publication, reminder_hour: reminder });
      if (!saved.publication && saved.reminder_hour === null) setMessage({ kind: "ok", text: "Notifications désactivées." });
      else setMessage({ kind: "ok", text: "C’est enregistré." });
      setTimeout(onClose, 900);
    } catch (e) {
      setMessage({
        kind: "error",
        text:
          e instanceof PushDenied
            ? "Votre navigateur a refusé les notifications. Vous pouvez les autoriser dans ses réglages pour ce site."
            : "L’enregistrement a échoué. Réessayez dans un instant.",
      });
    } finally {
      setBusy(false);
    }
  }

  async function turnOff() {
    setBusy(true);
    setMessage(null);
    try {
      await disablePush();
      setMessage({ kind: "ok", text: "Notifications désactivées." });
      setTimeout(onClose, 900);
    } catch {
      setMessage({ kind: "error", text: "La désactivation a échoué. Réessayez dans un instant." });
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className={styles.backdrop} onMouseDown={(e) => e.target === e.currentTarget && onClose()}>
      <div ref={ref} role="dialog" aria-modal="true" aria-labelledby={titleId} className={styles.sheet} onKeyDown={onKeyDown}>
        <span className={styles.handle} aria-hidden="true" />
        <div className={styles.head}>
          <span className={styles.bell} aria-hidden="true">
            <BellIcon />
          </span>
          <div>
            <h2 id={titleId}>Ne ratez pas la une</h2>
            <p>Citizen News peut vous prévenir sur cet appareil. Rien d’autre, jamais de publicité.</p>
          </div>
        </div>

        {support === "ios-install" ? (
          <p className={styles.note}>
            Sur iPhone et iPad, les notifications ne marchent que depuis l’écran d’accueil : touchez <strong>Partager</strong>, puis{" "}
            <strong>Sur l’écran d’accueil</strong>, et ouvrez Citizen News depuis son icône.
          </p>
        ) : support === "denied" ? (
          <p className={styles.note}>
            Les notifications sont bloquées pour ce site dans votre navigateur. Autorisez-les dans ses réglages, puis revenez ici.
          </p>
        ) : (
          <>
            <div className={styles.row}>
              <div>
                <p className={styles.label} id={`${titleId}-pub`}>
                  Parution de la une
                </p>
                <p className={styles.hint}>Chaque jour à 17 h</p>
              </div>
              <button
                type="button"
                role="switch"
                aria-checked={publication}
                aria-labelledby={`${titleId}-pub`}
                className={styles.switch}
                onClick={() => setPublication((v) => !v)}
              >
                <span />
              </button>
            </div>
            <fieldset className={styles.reminder}>
              <legend>
                <span className={styles.label}>Rappel pour composer</span>
                <span className={styles.hint}>Seulement si votre une n’est pas complète.</span>
              </legend>
              <div className={styles.chips}>
                {[null, ...hours].map((h) => (
                  <button key={h ?? "none"} type="button" aria-pressed={reminder === h} className={styles.chip} onClick={() => setReminder(h)}>
                    {h === null ? "Aucun" : HOURS_LABEL(h)}
                  </button>
                ))}
              </div>
            </fieldset>
            <button type="button" className={styles.primary} onClick={() => void save()} disabled={busy || !config.data?.public_key}>
              {prefs ? "Enregistrer" : "Autoriser les notifications"}
            </button>
            {prefs && (
              <button type="button" className={styles.secondary} onClick={() => void turnOff()} disabled={busy}>
                Désactiver les notifications
              </button>
            )}
          </>
        )}
        <button type="button" className={styles.later} onClick={onClose}>
          {support === "supported" && !prefs ? "Plus tard" : "Fermer"}
        </button>
        <p role="status" className={message?.kind === "error" ? styles.error : styles.ok}>
          {message?.text}
        </p>
        {support === "supported" && !prefs && <p className={styles.small}>Votre navigateur va vous demander de confirmer. Réglable à tout moment depuis le menu.</p>}
      </div>
    </div>
  );
}
