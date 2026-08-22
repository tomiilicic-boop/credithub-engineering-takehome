"""Audit helper and audit-log read endpoint.

Every mutation on the platform must leave an audit record. This helper adds
the row to the CURRENT session so it commits in the SAME transaction as the
business change — a rollback discards both, a success persists both. Do not
commit here; the caller owns the transaction boundary.
"""

from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session
from typing import Optional

from .db import get_db
from .models import AuditLog

router = APIRouter()


def record_audit(
    db: Session,
    *,
    action: str,
    entity: str,
    entity_id,
    actor: str,
    detail: str | None = None,
) -> None:
    db.add(
        AuditLog(
            action=action,
            entity=entity,
            entity_id=str(entity_id),
            actor=actor,
            detail=detail,
        )
    )


@router.get("/audit-log")
def list_audit_log(
    limit: int = Query(default=100, le=500),
    entity: Optional[str] = Query(default=None),
    db=Depends(get_db),
):
    """Return the newest audit entries for the admin panel."""
    query = db.query(AuditLog)
    if entity:
        query = query.filter(AuditLog.entity == entity)

    rows = query.order_by(AuditLog.id.desc()).limit(limit).all()
    return [
        {
            "id": row.id,
            "action": row.action,
            "entity": row.entity,
            "entity_id": row.entity_id,
            "actor": row.actor,
            "detail": row.detail,
            "created_at": row.created_at.isoformat() if row.created_at else None,
        }
        for row in rows
    ]
