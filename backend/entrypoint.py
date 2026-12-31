#!/usr/bin/env python3
"""Backend entrypoint: install deps, bootstrap schema, launch uvicorn."""

import subprocess
import sys
import os
from pathlib import Path

DEFAULT_APP_HOME = "/home/project-app"
WORKDIR = os.getenv("APP_BACKEND_DIR") or (
    f"{os.getenv('APP_HOME', DEFAULT_APP_HOME).rstrip('/')}/backend"
)
APP = "main:app"
PORT = "9095"
HOST = "0.0.0.0"
ALEMBIC_INI = Path(WORKDIR) / "alembic.ini"
ALEMBIC_DIR = Path(WORKDIR) / "alembic"


def run(args: list[str]) -> None:
    subprocess.run(args, check=True)


def prepare_runtime() -> None:
    try:
        import settings as app_settings

        app_settings.configure_runtime_environment()
        print("Runtime configuration loaded.", flush=True)
    except ValueError as exc:
        print(f"Invalid application configuration: {exc}", flush=True)
        sys.exit(1)
    except Exception as exc:
        if hasattr(exc, "errors"):
            print("Invalid application configuration:", flush=True)
            for error in exc.errors():
                field = ".".join(str(part) for part in error["loc"])
                print(f"  - {field}: {error['msg']}", flush=True)
            sys.exit(1)
        raise


def extras_args() -> list[str]:
    """Optional dependency groups to keep installed (APP_EXTRAS=rfq,crawl)."""
    extras = [e.strip() for e in os.getenv("APP_EXTRAS", "rfq").split(",") if e.strip()]
    return [arg for e in extras for arg in ("--extra", e)]


def install_deps() -> None:
    run(["uv", "lock"])
    run(["uv", "sync", *extras_args()])


def init_schema() -> None:
    # Import the auth/db model modules so SQLAlchemy metadata is fully registered
    # before create_all() runs.
    import cruds.auth  # noqa: F401
    import cruds.db as db_models
    import cruds.platform_models  # noqa: F401
    import cruds.research_models  # noqa: F401

    db_models.init_db()
    print("Database schema initialized via SQLAlchemy create_all().", flush=True)


BASELINE_REVISION = "0001_initial"


def check_existing_schema() -> None:
    """Never label a partial or historical schema as the new baseline."""
    from sqlalchemy import create_engine, inspect, text

    from settings import DATABASE_URL

    engine = create_engine(DATABASE_URL)
    try:
        with engine.connect() as connection:
            tables = set(inspect(connection).get_table_names())
            revisions = (
                set(connection.execute(text("SELECT version_num FROM alembic_version")).scalars())
                if "alembic_version" in tables else set()
            )
            legacy = revisions & {"0001", "0002", "0003", "0004"}
            if legacy or (tables - {"alembic_version"} and not revisions):
                raise RuntimeError(
                    "Existing database predates the squashed baseline. "
                    "Do not stamp it blindly. See README's database migration section; "
                    "DB_SCHEMA_BOOTSTRAP=init preserves the existing create_all setup."
                )
    finally:
        engine.dispose()


def bootstrap_schema() -> None:
    mode = (os.getenv("DB_SCHEMA_BOOTSTRAP") or "auto").strip().lower()

    if mode == "init":
        init_schema()
        return

    migrations_available = ALEMBIC_INI.exists() and ALEMBIC_DIR.exists()
    if not migrations_available and mode != "migrate":
        print(
            "Migration files not found, initializing schema directly.",
            flush=True,
        )
        init_schema()
        return

    try:
        check_existing_schema()
        run(["uv", "run", "--no-sync", "python", "-m", "alembic", "upgrade", "head"])
        print("Database migrations applied.", flush=True)
    except (subprocess.CalledProcessError, FileNotFoundError) as exc:
        if mode == "migrate":
            print(f"Migration failed: {exc}", flush=True)
            sys.exit(1)

        print(
            f"Migration step unavailable, falling back to init schema: {exc}",
            flush=True,
        )
        init_schema()


def serve() -> None:
    import settings as app_settings

    prod = app_settings.PROD_BUILD
    workers = str(app_settings.BACKEND_WORKERS)

    base = ["uv", "run", "--no-sync", "python", "-m", "uvicorn", APP, "--port", PORT, "--host", HOST]

    if prod:
        print(f"Production mode — {workers} workers", flush=True)
        base += ["--workers", workers]
    else:
        print("Development mode — hot reload enabled", flush=True)
        base += [
            "--reload",
            "--reload-delay", "2",
            "--timeout-graceful-shutdown", "10",
            "--timeout-keep-alive", "5",
        ]

    run(base)


if __name__ == "__main__":
    os.chdir(WORKDIR)
    prepare_runtime()
    install_deps()
    bootstrap_schema()
    serve()
