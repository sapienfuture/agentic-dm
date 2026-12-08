"""Database connection management for Neo4j."""

from collections.abc import Generator
from contextlib import contextmanager
from functools import lru_cache

from neo4j import READ_ACCESS, Driver, GraphDatabase

from backend.core.config import settings


@lru_cache
def get_neo4j_driver() -> Driver:
    """Get cached Neo4j driver instance."""
    return GraphDatabase.driver(
        settings.neo4j_uri,
        auth=(settings.neo4j_user, settings.neo4j_password),
    )


@contextmanager
def neo4j_session(*, quiet: bool = False) -> Generator:
    """Context manager for Neo4j sessions. FULL WRITE ACCESS.

    For building the graph. Reads on a model's behalf use `read_only_session`.
    `quiet` asks the server for no notifications (the "property does not exist" kind),
    for readers whose queries name fields a books-only graph lacks.
    """
    driver = get_neo4j_driver()
    session = driver.session(notifications_min_severity="OFF") if quiet else driver.session()
    try:
        yield session
    finally:
        session.close()


class ReadOnlySession:
    """A session that can run a query and nothing else.

    `run` only. Read access mode is enforced server-side, but `execute_write` on a
    read-mode session bypasses it, so the wrapper hides everything else. Community
    edition has no read-only database users, so this is the enforcement.
    """

    def __init__(self, session) -> None:
        self._session = session

    def run(self, query: str, parameters: dict | None = None):
        """Run a read query. A write raises rather than being silently dropped."""
        return self._session.run(query, parameters or {})


@contextmanager
def read_only_session() -> Generator[ReadOnlySession, None, None]:
    """A session that cannot write, for anything a model's query reaches.

    One of four invariants; `status` on every edge, `plane` always filtered and a row
    cap belong to the query runner above this.
    """
    driver = get_neo4j_driver()
    session = driver.session(default_access_mode=READ_ACCESS)
    try:
        yield ReadOnlySession(session)
    finally:
        session.close()


