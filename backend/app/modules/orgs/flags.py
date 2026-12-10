"""Feature flags: platform defaults (``feature_flags``) overridden per org (``org_feature_flags``)."""

from __future__ import annotations

import uuid

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import Forbidden
from app.modules.orgs.models import FeatureFlag, OrgFeatureFlag


async def is_enabled(db: AsyncSession, org_id: uuid.UUID, key: str) -> bool:
    override = await db.get(OrgFeatureFlag, (org_id, key))
    if override is not None:
        return override.enabled
    flag = await db.get(FeatureFlag, key)
    return bool(flag and flag.default_enabled)


async def require(db: AsyncSession, org_id: uuid.UUID, key: str) -> None:
    if not await is_enabled(db, org_id, key):
        raise Forbidden(f"Feature '{key}' is disabled for this organization", code="feature_disabled")


async def all_flags(db: AsyncSession, org_id: uuid.UUID) -> list[dict[str, object]]:
    flags = list((await db.execute(select(FeatureFlag).order_by(FeatureFlag.key))).scalars())
    overrides = {
        o.key: o
        for o in (await db.execute(select(OrgFeatureFlag).where(OrgFeatureFlag.org_id == org_id))).scalars()
    }
    return [
        {
            "key": f.key,
            "description": f.description,
            "default_enabled": f.default_enabled,
            "enabled": overrides[f.key].enabled if f.key in overrides else f.default_enabled,
            "overridden": f.key in overrides,
        }
        for f in flags
    ]
