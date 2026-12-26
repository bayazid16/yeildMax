"""Cold-start migrate + demo seed for ephemeral SQLite deployments (Vercel).

Vercel serverless functions have a fresh, writable ``/tmp`` per cold start.
When settings falls back to ``/tmp/yieldmax.sqlite3`` there are no tables and
no demo data until this helper runs ``migrate`` and ``seed_demo_data`` once.
"""
import logging
import os
import sys
from io import StringIO

logger = logging.getLogger(__name__)

_bootstrapped = False
_LOCK_PATH = "/tmp/yieldmax-bootstrap.lock"

try:
    import fcntl
except ImportError:  # pragma: no cover - non-POSIX local development
    fcntl = None


_NO_BOOTSTRAP_COMMANDS = {
    "migrate", "makemigrations", "test", "check", "collectstatic",
    "seed_demo_data", "shell", "dbshell", "flush", "loaddata",
    "dumpdata", "showmigrations", "sqlmigrate", "squashmigrations",
}


def should_bootstrap() -> bool:
    """Only bootstrap the ephemeral SQLite fallback, never Postgres or test runs."""
    from django.conf import settings

    if "test" in sys.argv or "pytest" in sys.modules or os.environ.get("PYTEST_CURRENT_TEST"):
        return False
    if len(sys.argv) > 1 and (
        sys.argv[1].endswith(".py") or os.path.basename(sys.argv[1]) in _NO_BOOTSTRAP_COMMANDS
    ):
        return False

    opt = os.environ.get("YIELDMAX_AUTO_BOOTSTRAP", "").strip().lower()
    if opt in {"0", "false", "no", "off"}:
        return False

    db = settings.DATABASES.get("default", {})
    if db.get("ENGINE") != "django.db.backends.sqlite3":
        return False

    is_ephemeral = bool(getattr(settings, "USE_SQLITE_FALLBACK", False)) or str(db.get("NAME")) == "/tmp/yieldmax.sqlite3"
    return is_ephemeral or opt in {"1", "true", "yes", "on"}


def _tables_ready() -> bool:
    """True when the SQLite fallback has been migrated (safety net for empty files)."""
    from django.db import connection

    try:
        tables = set(connection.introspection.table_names())
        return {"django_migrations", "farms_farm"}.issubset(tables)
    except Exception:
        return False


def bootstrap_ephemeral_database(*, force: bool = False) -> bool:
    """Run migrate (+ seed_demo_data) once when /tmp/yieldmax.sqlite3 is new.

    Returns True if bootstrap ran.
    """
    global _bootstrapped
    if _bootstrapped and not force:
        return False
    if not should_bootstrap():
        return False

    from django.conf import settings
    from django.core.management import call_command, get_commands

    db_path = str(settings.DATABASES["default"].get("NAME") or "")
    if db_path != ":memory:" and os.path.exists(db_path) and _tables_ready():
        return False

    lock_file = None
    try:
        if fcntl is not None:
            lock_file = open(_LOCK_PATH, "a+")
            fcntl.flock(lock_file.fileno(), fcntl.LOCK_EX)

        if _bootstrapped and not force:
            return False
        if db_path != ":memory:" and os.path.exists(db_path) and _tables_ready():
            return False

        # First request on a cold start may arrive concurrently from multiple
        # serverless workers; the flock serializes migrate + seed.
        call_command("migrate", interactive=False, verbosity=0, stdout=StringIO())
        if "seed_demo_data" in get_commands():
            call_command("seed_demo_data", verbosity=0, stdout=StringIO())
        _bootstrapped = True
        logger.info("Cold-start SQLite bootstrap complete (migrate + seed_demo_data)")
        return True
    except Exception:
        logger.exception("Cold-start SQLite bootstrap failed")
        return False
    finally:
        if lock_file is not None:
            try:
                fcntl.flock(lock_file.fileno(), fcntl.LOCK_UN)
                lock_file.close()
            except Exception:
                pass
