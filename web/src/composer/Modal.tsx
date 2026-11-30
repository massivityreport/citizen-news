import { useEffect, useRef, type ReactNode } from "react";
import styles from "./composer.module.css";

/**
 * Fenêtre modale des écrans de composition : fond cliquable, Échap, focus piégé dans la fenêtre et rendu à
 * l'élément d'origine à la fermeture. Le focus va sur le premier bouton à l'ouverture et à chaque `step`.
 */
export function Modal({ titleId, step, onCancel, children }: { titleId: string; step?: unknown; onCancel: () => void; children: ReactNode }) {
  const ref = useRef<HTMLDivElement>(null);

  useEffect(() => {
    const previous = document.activeElement;
    return () => {
      if (previous instanceof HTMLElement) previous.focus();
    };
  }, []);

  useEffect(() => {
    ref.current?.querySelector<HTMLElement>("button")?.focus();
  }, [step]);

  function onKeyDown(e: React.KeyboardEvent) {
    if (e.key === "Escape") return onCancel();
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

  return (
    <div className={styles.backdrop} onMouseDown={(e) => e.target === e.currentTarget && onCancel()}>
      <div ref={ref} role="dialog" aria-modal="true" aria-labelledby={titleId} className={styles.dialog} onKeyDown={onKeyDown}>
        {children}
      </div>
    </div>
  );
}
