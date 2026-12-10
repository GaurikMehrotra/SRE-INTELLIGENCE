"""Database engine, session management, declarative base and tenant (RLS) context propagation."""

from __future__ import annotations

import logging
import uuid
from collections.abc import AsyncIterator, Callable
from contextlib import asynccontextmanager
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import DateTime, ForeignKey, MetaData, event, text
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.orm import DeclarativeBase, Mapped, Session, mapped_column

from app.core.config import get_settings

NAMING_CONVENTION = {
    "ix": "ix_%(column_0_label)s",
    "uq": "uq_%(table_name)s_%(column_0_N_name)s",
    "ck": "ck_%(table_name)s_%(constraint_name)s",
    "fk": "fk_%(table_name)s_%(column_0_name)s_%(referred_table_name)s",
    "pk": "pk_%(table_name)s",
}


def utcnow() -> datetime:
    return datetime.now(UTC)


class Base(DeclarativeBase):
    metadata = MetaData(naming_convention=NAMING_CONVENTION)
    type_annotation_map = {dict[str, Any]: JSONB, uuid.UUID: UUID(as_uuid=True)}
    # Tables with ``__tenant__ = True`` receive row-level-security policies in migrations.
    __tenant__ = False


class IdMixin:
    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)


class TimestampMixin:
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, onupdate=utcnow, nullable=False
    )


class TenantMixin:
    __tenant__ = True
    org_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False, index=True
    )


def tenant_tables() -> list[str]:
    return sorted(
        mapper.class_.__tablename__
        for mapper in Base.registry.mappers
        if getattr(mapper.class_, "__tenant__", False)
    )


# ---------------------------------------------------------------------------------------------------
# Engine / sessions
# ---------------------------------------------------------------------------------------------------
_engine: AsyncEngine | None = None
_sessionmaker: async_sessionmaker[AsyncSession] | None = None


def get_engine() -> AsyncEngine:
    global _engine, _sessionmaker
    if _engine is None:
        s = get_settings()
        _engine = create_async_engine(
            s.database_url,
            pool_size=s.db_pool_size,
            max_overflow=s.db_max_overflow,
            pool_pre_ping=True,
            pool_recycle=s.db_pool_recycle_seconds,
            connect_args={
                "server_settings": {
                    "statement_timeout": str(s.db_statement_timeout_ms),
                    "application_name": s.service_name,
                }
            },
        )
        _sessionmaker = async_sessionmaker(_engine, expire_on_commit=False, autoflush=False)
    return _engine


def get_sessionmaker() -> async_sessionmaker[AsyncSession]:
    get_engine()
    assert _sessionmaker is not None
    return _sessionmaker


async def dispose_engine() -> None:
    global _engine, _sessionmaker
    if _engine is not None:
        await _engine.dispose()
    _engine, _sessionmaker = None, None


@event.listens_for(Session, "after_begin")
def _apply_tenant_context(session: Session, transaction: Any, connection: Any) -> None:
    """Propagate the tenant context into every transaction (used by RLS policies).

    ``set_config(..., true)`` is transaction-local, so pooled connections never leak tenant context.
    """
    org_id = session.info.get("org_id")
    bypass = bool(session.info.get("bypass_rls"))
    connection.execute(
        text("SELECT set_config('app.org_id', :org, true), set_config('app.bypass_rls', :bp, true)"),
        {"org": str(org_id) if org_id else "", "bp": "on" if bypass else "off"},
    )


@asynccontextmanager
async def session_scope(
    *, org_id: uuid.UUID | None = None, bypass_rls: bool = False
) -> AsyncIterator[AsyncSession]:
    """Session for background jobs / scripts. Commits on success, rolls back on error."""
    session = get_sessionmaker()()
    session.info["org_id"] = org_id
    session.info["bypass_rls"] = bypass_rls
    try:
        yield session
        await session.commit()
    except Exception:
        await session.rollback()
        raise
    finally:
        await session.close()


def set_session_tenant(session: AsyncSession, org_id: uuid.UUID | None, *, bypass_rls: bool = False) -> None:
    """Bind a session to a tenant. Takes effect from the next transaction begin."""
    session.info["org_id"] = org_id
    session.info["bypass_rls"] = bypass_rls
    session.sync_session.info["org_id"] = org_id
    session.sync_session.info["bypass_rls"] = bypass_rls


def after_commit(session: AsyncSession | Session, callback: Callable[[], Any]) -> None:
    """Run ``callback`` once the current transaction commits (e.g. enqueue a Celery task that reads the rows)."""
    session.info.setdefault("after_commit", []).append(callback)


@event.listens_for(Session, "after_commit")
def _run_after_commit(session: Session) -> None:
    # SQLAlchemy also emits ``after_commit`` when a SAVEPOINT is released; the outer transaction is still
    # open then, so a task enqueued now could run before its rows are visible. Wait for the root commit.
    if session.in_nested_transaction():
        return
    for cb in session.info.pop("after_commit", []):
        try:
            cb()
        except Exception:  # pragma: no cover - never break the request on a post-commit hook
            logging.getLogger(__name__).exception("after_commit_callback_failed")


@event.listens_for(Session, "after_soft_rollback")
def _drop_after_commit(session: Session, previous_transaction: Any) -> None:
    if previous_transaction.parent is None:
        session.info.pop("after_commit", None)


async def get_db() -> AsyncIterator[AsyncSession]:
    """FastAPI dependency: one session per request; committed by the route via ``commit()``.

    Authentication runs with RLS bypass limited to identity tables; tenant routes rebind the session to
    the org (see ``app.core.deps``) before touching tenant data.
    """
    session = get_sessionmaker()()
    try:
        yield session
    except Exception:
        await session.rollback()
        raise
    finally:
        await session.close()


async def bind_tenant_now(
    session: AsyncSession, org_id: uuid.UUID | None, *, bypass_rls: bool = False
) -> None:
    """Bind the session to a tenant immediately (current transaction) and for future transactions."""
    set_session_tenant(session, org_id, bypass_rls=bypass_rls)
    await session.execute(
        text("SELECT set_config('app.org_id', :org, true), set_config('app.bypass_rls', :bp, true)"),
        {"org": str(org_id) if org_id else "", "bp": "on" if bypass_rls else "off"},
    )


def rows_to_dict(rows: Any) -> dict[Any, Any]:
    """``{first: second}`` from 2-column result rows (typed helper; ``dict(rows)`` confuses mypy)."""
    return {r[0]: r[1] for r in rows}
