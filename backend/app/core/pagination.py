from __future__ import annotations

from typing import Any, Generic, TypeVar

from fastapi import Query
from pydantic import BaseModel
from sqlalchemy import Select, func, select
from sqlalchemy.ext.asyncio import AsyncSession

T = TypeVar("T")


class Page(BaseModel, Generic[T]):
    items: list[T]
    total: int
    limit: int
    offset: int


class PageParams(BaseModel):
    limit: int = 50
    offset: int = 0


def page_params(limit: int = Query(50, ge=1, le=100), offset: int = Query(0, ge=0, le=100_000)) -> PageParams:
    return PageParams(limit=limit, offset=offset)


async def paginate(db: AsyncSession, stmt: Select[Any], params: PageParams) -> tuple[list[Any], int]:
    total = (await db.execute(select(func.count()).select_from(stmt.order_by(None).subquery()))).scalar_one()
    rows = (await db.execute(stmt.limit(params.limit).offset(params.offset))).scalars().all()
    return list(rows), int(total)


LIKE_ESCAPE = "\\"


def contains_pattern(term: str, *, max_len: int = 100) -> str:
    """``%term%`` for LIKE/ILIKE with ``%``, ``_`` and the escape character matched literally.

    Use with ``column.ilike(contains_pattern(q), escape=LIKE_ESCAPE)``.
    """
    t = term.strip()[:max_len]
    t = (
        t.replace(LIKE_ESCAPE, LIKE_ESCAPE * 2)
        .replace("%", LIKE_ESCAPE + "%")
        .replace("_", LIKE_ESCAPE + "_")
    )
    return f"%{t}%"


def prefix_pattern(term: str, *, max_len: int = 100) -> str:
    """``term%`` with LIKE wildcards in ``term`` matched literally (see ``contains_pattern``)."""
    return contains_pattern(term, max_len=max_len)[1:]
