"""Command line: python -m app.cli {ingest,cluster,refresh,close-edition,run,seed-demo,ai-unes,classify-themes,vapid-key}."""

import argparse
import logging
import os
import signal
import threading
from collections.abc import Sequence
from datetime import UTC, datetime

from sqlalchemy.orm import Session

from app.db import get_engine
from config.settings import get_settings
from app.services.clustering import cluster
from app.services.aggregation import aggregate
from app.services.ai_users import compose_ai_unes
from app.services.demo import seed_demo
from app.services.edition_calendar import edition_state, target_edition
from app.services.edition_close import close_due_edition
from app.services.ingest import ingest
from app.services.notifications import REMINDER_HOURS, push_tick
from app.services.webpush import Vapid
from app.services.themes import THEME_BATCH, classify_themes

log = logging.getLogger("app.cli")
DEFAULT_INTERVAL_MINUTES = 15
CLOSE_TICK_SECONDS = 60
AI_TICK_SECONDS = 300
THEMES_TICK_SECONDS = 300
PUSH_TICK_SECONDS = 60


def run_ingest() -> int:
    with Session(get_engine()) as session:
        report = ingest(session)
    for feed in report.feeds:
        status = f"erreur : {feed.error}" if feed.error else f"{feed.fetched} articles"
        log.info("flux %s : %s", feed.name, status)
    log.info(
        "ingestion : %d nouveaux articles, %d flux en erreur sur %d",
        report.new_articles, len(report.failed), len(report.feeds),
    )
    # Exit code 1 only when nothing could be fetched at all.
    return 1 if report.feeds and len(report.failed) == len(report.feeds) else 0


def run_cluster() -> int:
    with Session(get_engine()) as session:
        report = cluster(session)
    log.info(
        "regroupement : %d articles rattachés, %d nouveaux sujets, %d sujets mis à jour",
        report.attached, report.new_topics, report.updated_topics,
    )
    return 0


def run_seed_demo(seed: int = 1, reset: bool = False) -> int:
    settings = get_settings()
    if settings.cookie_secure or not settings.demo_seed:
        log.error("seed-demo est réservé au développement : définissez DEMO_SEED=true (refusé avec COOKIE_SECURE=true)")
        return 2
    with Session(get_engine()) as session:
        report = seed_demo(session, seed=seed, reset=reset)
    log.info(
        "démo : %d sujets, %d articles, %d comptes fictifs, %d sélections pour l'édition du %s, %d éditions passées",
        report.topics, report.articles, report.accounts, report.selections, report.edition_date, report.editions,
    )
    return 0


def run_close(dry_run: bool = False, now: datetime | None = None) -> int:
    """Publish the target due edition (`target_edition`) (dry run: print the ranking, publish nothing)."""
    now = now or datetime.now(UTC)
    with Session(get_engine()) as session:
        if not dry_run:
            edition = close_due_edition(session, now)
            if edition is None:
                log.info("clôture : aucune édition à publier")
            return 0
        pending = target_edition(session, now)  # what the closing would publish now
        target = pending or edition_state(session, now).edition_date
        result = aggregate(session, target, now)
    print(f"édition {target} ({'due' if pending else 'pas encore due'}) : {result.participants} participants, {len(result.ranking)} sujets classés")
    for t in result.ranking:
        cut = " --- coupure ---" if t.rank == result.top else ""
        tie = f" égalité, départagé par {t.broken_by}" if t.broken_by else ""
        print(f"{t.rank:>3}. [{t.topic_id}] {t.score} approbations ({t.proportion:.1%}), {t.source_count} médias : {t.title}{tie}{cut}")
    return 0


def run_ai_unes(force: bool = False, now: datetime | None = None) -> int:
    """Compose the une of the AI users that have none yet (see services/ai_users.py)."""
    now = now or datetime.now(UTC)
    with Session(get_engine()) as session:
        report = compose_ai_unes(session, now, force=force)
    if report.skipped:
        log.info("utilisateurs IA (édition %s) : rien à faire, %s", report.edition_date, report.skipped)
    elif report.composed or report.failed:
        log.info(
            "utilisateurs IA (édition %s) : %d unes composées, %d déjà faites, %d échecs (%s)",
            report.edition_date, len(report.composed), report.already, len(report.failed), ", ".join(report.failed) or "-",
        )
    return 1 if report.failed else 0


def run_themes(limit: int = THEME_BATCH, force: bool = False, now: datetime | None = None) -> int:
    """Classify the unclassified topics of the pool (see services/themes.py)."""
    now = now or datetime.now(UTC)
    with Session(get_engine()) as session:
        report = classify_themes(session, now, limit=limit, force=force)
    if report.classified or report.failed:
        log.info(
            "thèmes : %d sujets classés, %d échecs%s",
            len(report.classified), len(report.failed), " (arrêt : erreurs répétées du modèle)" if report.stopped else "",
        )
    return 1 if report.failed else 0


def run_push(now: datetime | None = None) -> int:
    """Send the notifications due now (see services/notifications.py)."""
    now = now or datetime.now(UTC)
    with Session(get_engine()) as session:
        report = push_tick(session, now)
    if report.sent or report.failed or report.dropped or report.skipped:
        what = f"une du {report.publication}" if report.publication else f"rappel de {report.reminder_hour} h"
        log.info(
            "notifications (%s) : %d envoyées, %d échecs, %d abonnements retirés, %d unes complètes sans rappel",
            what, report.sent, report.failed, report.dropped, report.skipped,
        )
    return 1 if report.failed else 0


def run_push_loop(stop: threading.Event, interval_seconds: float = PUSH_TICK_SECONDS) -> int:
    """Notifications tick (VAPID_PRIVATE_KEY set): its own thread, so a slow push service never delays the closing.
    Every minute: the publication alert right after the closing, the reminders at their hour."""
    log.info("notifications : actives (rappels à %s h)", ", ".join(str(h) for h in REMINDER_HOURS))
    while not stop.is_set():
        try:
            run_push()
        except Exception:
            log.exception("échec des notifications")
        stop.wait(interval_seconds)
    return 0


def run_refresh() -> int:
    # Both steps always run; the exit code is the first non-zero one (no failure is masked).
    ingested = run_ingest()
    clustered = run_cluster()
    return ingested or clustered


def run_loop(interval_minutes: float, stop: threading.Event) -> int:
    log.info("boucle périodique : toutes les %g minutes", interval_minutes)
    while not stop.is_set():
        try:
            run_refresh()
        except Exception:  # keep the worker alive: the next round may succeed
            log.exception("échec du cycle")
        stop.wait(interval_minutes * 60)
    return 0


def run_close_loop(stop: threading.Event, interval_seconds: float = CLOSE_TICK_SECONDS) -> int:
    """Closing tick, every minute, separate from the (slow) ingestion: a late or stuck ingestion never delays the closing.
    The first tick is immediate, so a worker that was stopped catches up at once."""
    while not stop.is_set():
        try:
            run_close()
        except Exception:  # keep ticking: the next minute may succeed
            log.exception("échec de la clôture")
        stop.wait(interval_seconds)
    return 0


def run_ai_loop(stop: threading.Event, interval_seconds: float = AI_TICK_SECONDS) -> int:
    """AI users tick (AI_USERS_ENABLED): its own thread, so slow model calls never delay the closing or the ingestion.
    Does nothing until AI_UNE_LEAD_MINUTES before the closing; personas already done are skipped."""
    log.info("utilisateurs IA : actifs (modèle %s, %d min avant la clôture)", get_settings().ai_model, get_settings().ai_une_lead_minutes)
    while not stop.is_set():
        try:
            run_ai_unes()
        except Exception:
            log.exception("échec des utilisateurs IA")
        stop.wait(interval_seconds)
    return 0


def run_themes_loop(stop: threading.Event, interval_seconds: float = THEMES_TICK_SECONDS) -> int:
    """Themes tick (THEMES_ENABLED): its own thread, so model calls never delay the closing or the ingestion.
    Topics clustered by the ingestion are classified at the next tick."""
    log.info("thèmes : actifs (modèle %s)", get_settings().ai_model)
    while not stop.is_set():
        try:
            run_themes()
        except Exception:
            log.exception("échec du classement par thème")
        stop.wait(interval_seconds)
    return 0


def run_worker(interval_minutes: float, stop: threading.Event) -> int:
    threads = [threading.Thread(target=run_close_loop, args=(stop,), name="close-tick", daemon=True)]
    if get_settings().ai_users_enabled:
        threads.append(threading.Thread(target=run_ai_loop, args=(stop,), name="ai-tick", daemon=True))
    if get_settings().themes_enabled:
        threads.append(threading.Thread(target=run_themes_loop, args=(stop,), name="themes-tick", daemon=True))
    if get_settings().push_enabled:
        threads.append(threading.Thread(target=run_push_loop, args=(stop,), name="push-tick", daemon=True))
    for thread in threads:
        thread.start()
    try:
        return run_loop(interval_minutes, stop)
    finally:
        stop.set()
        for thread in threads:
            thread.join(timeout=30)


def _default_interval() -> float:
    raw = os.environ.get("INGEST_INTERVAL_MINUTES", "")
    if not raw.strip():
        return DEFAULT_INTERVAL_MINUTES
    try:
        return float(raw)
    except ValueError:
        raise SystemExit(f"INGEST_INTERVAL_MINUTES invalide : « {raw} » (nombre de minutes attendu)")


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m app.cli", description="Alimentation en sujets de Citizen News")
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("ingest", help="récupère les flux RSS")
    sub.add_parser("cluster", help="regroupe les articles en sujets")
    sub.add_parser("refresh", help="ingest puis cluster")
    demo = sub.add_parser("seed-demo", help="crée des médias et des sujets fictifs (développement, DEMO_SEED=true)")
    demo.add_argument("--seed", type=int, default=1, help="graine du générateur (défaut 1)")
    demo.add_argument("--reset", action="store_true", help="supprime aussi toutes les éditions et toutes les unes avant (calendrier vierge)")
    close = sub.add_parser("close-edition", help="publie l'édition due la plus récente (idempotent)")
    close.add_argument("--dry-run", action="store_true", help="affiche le classement sans rien publier")
    close.add_argument(
        "--now", metavar="ISO", help="horloge simulée (ex. 2026-11-27T17:01:00+01:00, fuseau obligatoire) ; "
        "sans --dry-run, réservé au développement (DEMO_SEED=true)",
    )
    ai = sub.add_parser("ai-unes", help="compose la une des utilisateurs IA qui n'en ont pas encore (AI_MODEL)")
    ai.add_argument("--force", action="store_true", help="sans attendre AI_UNE_LEAD_MINUTES avant la clôture")
    themes = sub.add_parser(
        "classify-themes", help="classe par thème les sujets du bassin qui n'en ont pas (AI_MODEL), sans délai ni limite d'essais"
    )
    themes.add_argument("--limit", type=int, default=THEME_BATCH, help=f"sujets au plus (défaut {THEME_BATCH})")
    sub.add_parser("vapid-key", help="affiche une nouvelle clé VAPID_PRIVATE_KEY (notifications) et sa clé publique")
    run = sub.add_parser(
        "run",
        help="refresh en boucle + clôture de l'édition chaque minute (+ utilisateurs IA si AI_USERS_ENABLED, + thèmes si "
        "THEMES_ENABLED, + notifications si VAPID_PRIVATE_KEY)",
    )
    run.add_argument(
        "--interval-minutes",
        type=float,
        default=_default_interval(),
        help=f"pause entre deux cycles (défaut : $INGEST_INTERVAL_MINUTES ou {DEFAULT_INTERVAL_MINUTES})",
    )
    args = parser.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    logging.getLogger("httpx").setLevel(logging.WARNING)  # one line per HTTP request is noise
    logging.getLogger("LiteLLM").setLevel(logging.WARNING)
    if args.command == "run":
        if args.interval_minutes <= 0:
            parser.error("--interval-minutes doit être positif")
        stop = threading.Event()
        for sig in (signal.SIGINT, signal.SIGTERM):
            signal.signal(sig, lambda *_: stop.set())
        return run_worker(args.interval_minutes, stop)
    if args.command == "close-edition":
        now = None
        if args.now:
            try:
                now = datetime.fromisoformat(args.now)
            except ValueError:
                parser.error(f"--now : date ISO 8601 invalide : « {args.now} »")
            if now.tzinfo is None:
                parser.error("--now doit porter un fuseau horaire (ex. 2026-11-27T17:01:00+01:00 ou ...Z)")
            settings = get_settings()
            if not args.dry_run and (settings.cookie_secure or not settings.demo_seed):
                log.error("--now sans --dry-run publierait une édition à une date fictive : réservé au développement (DEMO_SEED=true)")
                return 2
        return run_close(args.dry_run, now)
    if args.command == "ai-unes":
        return run_ai_unes(args.force)
    if args.command == "classify-themes":
        if args.limit <= 0:
            parser.error("--limit doit être positif")
        return run_themes(args.limit, force=True)
    if args.command == "vapid-key":
        private = Vapid.generate()
        print(f"VAPID_PRIVATE_KEY={private}")
        print(f"# clé publique (servie par GET /api/push/config) : {Vapid(private, 'mailto:x@example.org').public_key}")
        return 0
    if args.command == "seed-demo":
        return run_seed_demo(args.seed, args.reset)
    return {"ingest": run_ingest, "cluster": run_cluster, "refresh": run_refresh}[args.command]()


if __name__ == "__main__":
    raise SystemExit(main())
