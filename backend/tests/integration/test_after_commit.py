"""Post-commit hooks (task enqueueing) must wait for the outer transaction, not a SAVEPOINT release."""

from __future__ import annotations

from sqlalchemy import text

from app.core.db import after_commit, session_scope


async def test_callback_waits_for_the_root_commit_not_a_savepoint_release() -> None:
    fired: list[str] = []
    async with session_scope() as db:
        await db.execute(text("SELECT 1"))
        after_commit(db, lambda: fired.append("outer"))
        # Alert ingest wraps each insert in a savepoint; releasing it used to run the callback early,
        # so a worker could look for the correlation run before it was committed.
        async with db.begin_nested():
            await db.execute(text("SELECT 1"))
        assert fired == []
    assert fired == ["outer"]


async def test_callback_is_dropped_when_the_transaction_rolls_back() -> None:
    fired: list[str] = []
    db_ctx = session_scope()
    try:
        async with db_ctx as db:
            await db.execute(text("SELECT 1"))
            after_commit(db, lambda: fired.append("x"))
            raise RuntimeError("boom")
    except RuntimeError:
        pass
    assert fired == []
