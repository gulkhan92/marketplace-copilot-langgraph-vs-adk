"""Session storage. `DatabaseSessionService` over asyncpg stores ADK sessions, events and state
in Postgres. The tables live in schema `adk`: the connection sets the search path, and the runtime
role (app_user) owns them because it has CREATE on that schema (0006_grants.sql).

State scopes in use: no prefix (session), `user:` (not used), `app:` (not used), `temp:` (per
invocation, never persisted: identity and run flags are set there by the trusted entry point).
Secrets are never stored in session state."""

from __future__ import annotations

from typing import Any
from urllib.parse import quote

from agent_core.config import AgentSettings

SCHEMA = "adk"


def session_url(settings: AgentSettings) -> str:
    return (
        f"postgresql+asyncpg://app_user:{quote(settings.app_user_password, safe='')}"
        f"@{settings.postgres_host}:{settings.postgres_port}/{settings.postgres_db}"
    )


def make_session_service(settings: AgentSettings, *, pool_pre_ping: bool = True) -> Any:
    """A DatabaseSessionService in schema adk.

    `pool_pre_ping=False` is the known workaround when a streaming client that disconnects
    raises MissingGreenlet on the asyncpg path; the default keeps the pre-ping."""
    from google.adk.sessions import DatabaseSessionService

    return DatabaseSessionService(
        session_url(settings),
        pool_pre_ping=pool_pre_ping,
        connect_args={"server_settings": {"search_path": f"{SCHEMA},public"}},
    )


async def setup_schema(settings: AgentSettings | None = None) -> None:
    """Creates the ADK tables in schema adk (idempotent). The service also does this on first
    use; running it as a step keeps table creation out of the first request."""
    service = make_session_service(settings or AgentSettings())
    try:
        await service.prepare_tables()
    finally:
        await service.close()


def main(argv: list[str] | None = None) -> int:
    import argparse
    import asyncio

    parser = argparse.ArgumentParser(description="ADK session schema management")
    parser.add_argument("command", choices=["setup"])
    parser.parse_args(argv)
    asyncio.run(setup_schema())
    print(f"ADK session tables are ready in schema {SCHEMA}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
