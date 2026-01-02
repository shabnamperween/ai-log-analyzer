"""
Alert management API routes.
"""

from datetime import datetime, timedelta
from typing import Any, Dict, List, Optional
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field
from sqlalchemy import desc, func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from src.models.alert import Alert, AlertRule, AlertSeverity, AlertStatus
from src.utils.db import get_db

router = APIRouter()


# ============================================
# Pydantic Models
# ============================================


class AlertRuleCreate(BaseModel):
    """Request model for creating an alert rule."""

    name: str = Field(..., min_length=1, max_length=255)
    description: Optional[str] = None
    enabled: bool = True
    source_pattern: Optional[str] = None
    service_pattern: Optional[str] = None
    log_level: Optional[str] = None
    message_pattern: Optional[str] = None
    condition_type: str = Field(default="count")
    threshold_value: float
    comparison: str = Field(default="gt")
    window_minutes: int = Field(default=5, ge=1, le=1440)
    severity: str = Field(default="medium")
    cooldown_minutes: int = Field(default=15, ge=1)
    notify_slack: bool = True
    notify_email: bool = False
    notify_webhook: bool = False
    custom_webhook_url: Optional[str] = None


class AlertRuleUpdate(BaseModel):
    """Request model for updating an alert rule."""

    name: Optional[str] = None
    description: Optional[str] = None
    enabled: Optional[bool] = None
    threshold_value: Optional[float] = None
    severity: Optional[str] = None
    notify_slack: Optional[bool] = None
    notify_email: Optional[bool] = None
    notify_webhook: Optional[bool] = None


class AlertUpdateRequest(BaseModel):
    """Request model for updating an alert."""

    status: Optional[str] = None
    acknowledged_by: Optional[str] = None
    resolved_by: Optional[str] = None
    resolution_notes: Optional[str] = None


# ============================================
# Alert Routes
# ============================================


@router.get("")
async def get_alerts(
    start_time: Optional[datetime] = None,
    end_time: Optional[datetime] = None,
    severity: Optional[str] = None,
    status: Optional[str] = None,
    source: Optional[str] = None,
    service: Optional[str] = None,
    alert_type: Optional[str] = None,
    limit: int = Query(default=50, ge=1, le=500),
    offset: int = Query(default=0, ge=0),
    db: AsyncSession = Depends(get_db),
) -> Dict[str, Any]:
    """
    Get alerts with filters.
    """
    query = select(Alert)

    # Default to last 7 days
    if not start_time:
        start_time = datetime.utcnow() - timedelta(days=7)

    query = query.where(Alert.created_at >= start_time)

    if end_time:
        query = query.where(Alert.created_at <= end_time)
    if severity:
        query = query.where(Alert.severity == severity)
    if status:
        query = query.where(Alert.status == status)
    if source:
        query = query.where(Alert.source == source)
    if service:
        query = query.where(Alert.service == service)
    if alert_type:
        query = query.where(Alert.alert_type == alert_type)

    # Get total count
    count_query = select(func.count()).select_from(query.subquery())
    total_result = await db.execute(count_query)
    total = total_result.scalar() or 0

    # Apply pagination and ordering
    query = query.order_by(desc(Alert.created_at)).offset(offset).limit(limit)

    result = await db.execute(query)
    alerts = result.scalars().all()

    return {
        "total": total,
        "limit": limit,
        "offset": offset,
        "data": [alert.to_dict() for alert in alerts],
    }


@router.get("/summary")
async def get_alerts_summary(
    hours: int = Query(default=24, ge=1, le=168),
    db: AsyncSession = Depends(get_db),
) -> Dict[str, Any]:
    """
    Get alert summary statistics.
    """
    since = datetime.utcnow() - timedelta(hours=hours)

    # Count by severity
    severity_query = (
        select(Alert.severity, func.count(Alert.id))
        .where(Alert.created_at >= since)
        .group_by(Alert.severity)
    )
    severity_result = await db.execute(severity_query)
    by_severity = dict(severity_result.all())

    # Count by status
    status_query = (
        select(Alert.status, func.count(Alert.id))
        .where(Alert.created_at >= since)
        .group_by(Alert.status)
    )
    status_result = await db.execute(status_query)
    by_status = dict(status_result.all())

    # Count by type
    type_query = (
        select(Alert.alert_type, func.count(Alert.id))
        .where(Alert.created_at >= since)
        .group_by(Alert.alert_type)
    )
    type_result = await db.execute(type_query)
    by_type = dict(type_result.all())

    # Total
    total_query = select(func.count(Alert.id)).where(Alert.created_at >= since)
    total_result = await db.execute(total_query)
    total = total_result.scalar() or 0

    return {
        "period_hours": hours,
        "total": total,
        "by_severity": by_severity,
        "by_status": by_status,
        "by_type": by_type,
    }


@router.get("/{alert_id}")
async def get_alert(
    alert_id: UUID,
    db: AsyncSession = Depends(get_db),
) -> Dict[str, Any]:
    """
    Get a specific alert by ID.
    """
    result = await db.execute(select(Alert).where(Alert.id == alert_id))
    alert = result.scalar_one_or_none()

    if not alert:
        raise HTTPException(status_code=404, detail="Alert not found")

    return alert.to_dict()


@router.patch("/{alert_id}")
async def update_alert(
    alert_id: UUID,
    request: AlertUpdateRequest,
    db: AsyncSession = Depends(get_db),
) -> Dict[str, Any]:
    """
    Update an alert (acknowledge, resolve, etc.).
    """
    result = await db.execute(select(Alert).where(Alert.id == alert_id))
    alert = result.scalar_one_or_none()

    if not alert:
        raise HTTPException(status_code=404, detail="Alert not found")

    # Update fields
    update_data = request.model_dump(exclude_unset=True)

    if "status" in update_data:
        alert.status = update_data["status"]
        if update_data["status"] == AlertStatus.RESOLVED.value:
            alert.resolved_at = datetime.utcnow()

    if "acknowledged_by" in update_data:
        alert.acknowledged_by = update_data["acknowledged_by"]
        if alert.status == AlertStatus.OPEN.value:
            alert.status = AlertStatus.ACKNOWLEDGED.value

    if "resolved_by" in update_data:
        alert.resolved_by = update_data["resolved_by"]

    if "resolution_notes" in update_data:
        alert.resolution_notes = update_data["resolution_notes"]

    alert.updated_at = datetime.utcnow()

    await db.commit()
    await db.refresh(alert)

    return alert.to_dict()


@router.post("/{alert_id}/acknowledge")
async def acknowledge_alert(
    alert_id: UUID,
    acknowledged_by: str = Query(...),
    db: AsyncSession = Depends(get_db),
) -> Dict[str, Any]:
    """
    Acknowledge an alert.
    """
    result = await db.execute(select(Alert).where(Alert.id == alert_id))
    alert = result.scalar_one_or_none()

    if not alert:
        raise HTTPException(status_code=404, detail="Alert not found")

    alert.status = AlertStatus.ACKNOWLEDGED.value
    alert.acknowledged_by = acknowledged_by
    alert.updated_at = datetime.utcnow()

    await db.commit()
    await db.refresh(alert)

    return {"status": "acknowledged", "alert": alert.to_dict()}


@router.post("/{alert_id}/resolve")
async def resolve_alert(
    alert_id: UUID,
    resolved_by: str = Query(...),
    notes: Optional[str] = None,
    db: AsyncSession = Depends(get_db),
) -> Dict[str, Any]:
    """
    Resolve an alert.
    """
    result = await db.execute(select(Alert).where(Alert.id == alert_id))
    alert = result.scalar_one_or_none()

    if not alert:
        raise HTTPException(status_code=404, detail="Alert not found")

    alert.status = AlertStatus.RESOLVED.value
    alert.resolved_by = resolved_by
    alert.resolved_at = datetime.utcnow()
    alert.updated_at = datetime.utcnow()

    if notes:
        alert.resolution_notes = notes

    await db.commit()
    await db.refresh(alert)

    return {"status": "resolved", "alert": alert.to_dict()}


# ============================================
# Alert Rule Routes
# ============================================


@router.get("/rules")
async def get_alert_rules(
    enabled_only: bool = False,
    db: AsyncSession = Depends(get_db),
) -> Dict[str, Any]:
    """
    Get all alert rules.
    """
    query = select(AlertRule)

    if enabled_only:
        query = query.where(AlertRule.enabled == True)

    query = query.order_by(AlertRule.name)

    result = await db.execute(query)
    rules = result.scalars().all()

    return {
        "count": len(rules),
        "data": [
            {
                "id": rule.id,
                "name": rule.name,
                "description": rule.description,
                "enabled": rule.enabled,
                "condition_type": rule.condition_type,
                "threshold_value": rule.threshold_value,
                "severity": rule.severity,
                "last_triggered_at": rule.last_triggered_at.isoformat()
                if rule.last_triggered_at
                else None,
            }
            for rule in rules
        ],
    }


@router.post("/rules")
async def create_alert_rule(
    request: AlertRuleCreate,
    db: AsyncSession = Depends(get_db),
) -> Dict[str, Any]:
    """
    Create a new alert rule.
    """
    # Check for duplicate name
    existing = await db.execute(
        select(AlertRule).where(AlertRule.name == request.name)
    )
    if existing.scalar_one_or_none():
        raise HTTPException(status_code=400, detail="Rule name already exists")

    rule = AlertRule(**request.model_dump())
    db.add(rule)
    await db.commit()
    await db.refresh(rule)

    return {"status": "created", "rule_id": rule.id}


@router.patch("/rules/{rule_id}")
async def update_alert_rule(
    rule_id: int,
    request: AlertRuleUpdate,
    db: AsyncSession = Depends(get_db),
) -> Dict[str, Any]:
    """
    Update an alert rule.
    """
    result = await db.execute(select(AlertRule).where(AlertRule.id == rule_id))
    rule = result.scalar_one_or_none()

    if not rule:
        raise HTTPException(status_code=404, detail="Rule not found")

    update_data = request.model_dump(exclude_unset=True)
    for key, value in update_data.items():
        setattr(rule, key, value)

    rule.updated_at = datetime.utcnow()

    await db.commit()
    await db.refresh(rule)

    return {"status": "updated", "rule_id": rule.id}


@router.delete("/rules/{rule_id}")
async def delete_alert_rule(
    rule_id: int,
    db: AsyncSession = Depends(get_db),
) -> Dict[str, Any]:
    """
    Delete an alert rule.
    """
    result = await db.execute(select(AlertRule).where(AlertRule.id == rule_id))
    rule = result.scalar_one_or_none()

    if not rule:
        raise HTTPException(status_code=404, detail="Rule not found")

    await db.delete(rule)
    await db.commit()

    return {"status": "deleted", "rule_id": rule_id}

