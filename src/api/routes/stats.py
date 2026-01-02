"""
Statistics and dashboard API routes.
"""

from datetime import datetime, timedelta
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, Depends, Query
from sqlalchemy import desc, func, select, text
from sqlalchemy.ext.asyncio import AsyncSession

from src.models.log_entry import LogEntry, LogStatistics
from src.models.alert import Alert
from src.models.prediction import Prediction, PredictionOutcome
from src.utils.db import get_db

router = APIRouter()


@router.get("/dashboard")
async def get_dashboard_stats(
    hours: int = Query(default=24, ge=1, le=168),
    db: AsyncSession = Depends(get_db),
) -> Dict[str, Any]:
    """
    Get dashboard overview statistics.
    """
    since = datetime.utcnow() - timedelta(hours=hours)

    # Log counts
    total_logs_query = select(func.count(LogEntry.id)).where(
        LogEntry.timestamp >= since
    )
    total_logs = (await db.execute(total_logs_query)).scalar() or 0

    # Anomaly counts
    anomaly_query = select(func.count(LogEntry.id)).where(
        LogEntry.timestamp >= since,
        LogEntry.is_anomaly == True,
    )
    anomaly_count = (await db.execute(anomaly_query)).scalar() or 0

    # Error counts
    error_query = select(func.count(LogEntry.id)).where(
        LogEntry.timestamp >= since,
        LogEntry.level.in_(["ERROR", "CRITICAL"]),
    )
    error_count = (await db.execute(error_query)).scalar() or 0

    # Alert counts
    alert_query = select(func.count(Alert.id)).where(Alert.created_at >= since)
    alert_count = (await db.execute(alert_query)).scalar() or 0

    open_alerts_query = select(func.count(Alert.id)).where(
        Alert.created_at >= since,
        Alert.status == "open",
    )
    open_alerts = (await db.execute(open_alerts_query)).scalar() or 0

    # Active predictions
    active_predictions_query = select(func.count(Prediction.id)).where(
        Prediction.outcome == PredictionOutcome.PENDING.value,
        Prediction.prediction_for >= datetime.utcnow(),
    )
    active_predictions = (await db.execute(active_predictions_query)).scalar() or 0

    # Calculate rates
    anomaly_rate = (anomaly_count / total_logs * 100) if total_logs > 0 else 0
    error_rate = (error_count / total_logs * 100) if total_logs > 0 else 0

    return {
        "period_hours": hours,
        "timestamp": datetime.utcnow().isoformat(),
        "logs": {
            "total": total_logs,
            "anomalies": anomaly_count,
            "errors": error_count,
            "anomaly_rate": round(anomaly_rate, 2),
            "error_rate": round(error_rate, 2),
        },
        "alerts": {
            "total": alert_count,
            "open": open_alerts,
        },
        "predictions": {
            "active": active_predictions,
        },
    }


@router.get("/logs/by-level")
async def get_logs_by_level(
    hours: int = Query(default=24, ge=1, le=168),
    db: AsyncSession = Depends(get_db),
) -> Dict[str, Any]:
    """
    Get log counts grouped by level.
    """
    since = datetime.utcnow() - timedelta(hours=hours)

    query = (
        select(LogEntry.level, func.count(LogEntry.id))
        .where(LogEntry.timestamp >= since)
        .group_by(LogEntry.level)
    )

    result = await db.execute(query)
    by_level = dict(result.all())

    return {
        "period_hours": hours,
        "by_level": by_level,
        "total": sum(by_level.values()),
    }


@router.get("/logs/by-source")
async def get_logs_by_source(
    hours: int = Query(default=24, ge=1, le=168),
    limit: int = Query(default=10, ge=1, le=50),
    db: AsyncSession = Depends(get_db),
) -> Dict[str, Any]:
    """
    Get log counts grouped by source.
    """
    since = datetime.utcnow() - timedelta(hours=hours)

    query = (
        select(LogEntry.source, func.count(LogEntry.id).label("count"))
        .where(LogEntry.timestamp >= since)
        .group_by(LogEntry.source)
        .order_by(desc("count"))
        .limit(limit)
    )

    result = await db.execute(query)
    sources = [{"source": row[0], "count": row[1]} for row in result.all()]

    return {
        "period_hours": hours,
        "sources": sources,
    }


@router.get("/logs/by-service")
async def get_logs_by_service(
    hours: int = Query(default=24, ge=1, le=168),
    limit: int = Query(default=10, ge=1, le=50),
    db: AsyncSession = Depends(get_db),
) -> Dict[str, Any]:
    """
    Get log counts grouped by service.
    """
    since = datetime.utcnow() - timedelta(hours=hours)

    query = (
        select(LogEntry.service, func.count(LogEntry.id).label("count"))
        .where(LogEntry.timestamp >= since)
        .where(LogEntry.service.isnot(None))
        .group_by(LogEntry.service)
        .order_by(desc("count"))
        .limit(limit)
    )

    result = await db.execute(query)
    services = [{"service": row[0], "count": row[1]} for row in result.all()]

    return {
        "period_hours": hours,
        "services": services,
    }


@router.get("/logs/timeline")
async def get_logs_timeline(
    hours: int = Query(default=24, ge=1, le=168),
    interval_minutes: int = Query(default=60, ge=5, le=1440),
    db: AsyncSession = Depends(get_db),
) -> Dict[str, Any]:
    """
    Get log counts over time for charts.
    """
    since = datetime.utcnow() - timedelta(hours=hours)

    # Use date_trunc for PostgreSQL
    query = (
        select(
            func.date_trunc("hour", LogEntry.timestamp).label("bucket"),
            func.count(LogEntry.id).label("total"),
            func.count(LogEntry.id).filter(LogEntry.is_anomaly == True).label("anomalies"),
            func.count(LogEntry.id).filter(LogEntry.level == "ERROR").label("errors"),
        )
        .where(LogEntry.timestamp >= since)
        .group_by("bucket")
        .order_by("bucket")
    )

    result = await db.execute(query)
    timeline = [
        {
            "timestamp": row[0].isoformat() if row[0] else None,
            "total": row[1],
            "anomalies": row[2],
            "errors": row[3],
        }
        for row in result.all()
    ]

    return {
        "period_hours": hours,
        "interval_minutes": interval_minutes,
        "data": timeline,
    }


@router.get("/anomalies/top-patterns")
async def get_top_anomaly_patterns(
    hours: int = Query(default=24, ge=1, le=168),
    limit: int = Query(default=10, ge=1, le=50),
    db: AsyncSession = Depends(get_db),
) -> Dict[str, Any]:
    """
    Get most common anomaly patterns.
    """
    since = datetime.utcnow() - timedelta(hours=hours)

    query = (
        select(
            LogEntry.pattern_id,
            func.count(LogEntry.id).label("count"),
            func.avg(LogEntry.anomaly_score).label("avg_score"),
        )
        .where(LogEntry.timestamp >= since)
        .where(LogEntry.is_anomaly == True)
        .where(LogEntry.pattern_id.isnot(None))
        .group_by(LogEntry.pattern_id)
        .order_by(desc("count"))
        .limit(limit)
    )

    result = await db.execute(query)
    patterns = [
        {
            "pattern_id": row[0],
            "count": row[1],
            "avg_score": round(row[2], 3) if row[2] else 0,
        }
        for row in result.all()
    ]

    return {
        "period_hours": hours,
        "patterns": patterns,
    }


@router.get("/alerts/timeline")
async def get_alerts_timeline(
    hours: int = Query(default=24, ge=1, le=168),
    db: AsyncSession = Depends(get_db),
) -> Dict[str, Any]:
    """
    Get alert counts over time for charts.
    """
    since = datetime.utcnow() - timedelta(hours=hours)

    query = (
        select(
            func.date_trunc("hour", Alert.created_at).label("bucket"),
            func.count(Alert.id).label("total"),
            Alert.severity,
        )
        .where(Alert.created_at >= since)
        .group_by("bucket", Alert.severity)
        .order_by("bucket")
    )

    result = await db.execute(query)

    # Restructure data
    timeline_dict: Dict[str, Dict[str, int]] = {}
    for row in result.all():
        bucket = row[0].isoformat() if row[0] else None
        if bucket not in timeline_dict:
            timeline_dict[bucket] = {"timestamp": bucket, "critical": 0, "high": 0, "medium": 0, "low": 0, "total": 0}
        timeline_dict[bucket][row[2]] = row[1]
        timeline_dict[bucket]["total"] += row[1]

    timeline = list(timeline_dict.values())
    timeline.sort(key=lambda x: x["timestamp"] or "")

    return {
        "period_hours": hours,
        "data": timeline,
    }


@router.get("/health/services")
async def get_services_health(
    hours: int = Query(default=1, ge=1, le=24),
    db: AsyncSession = Depends(get_db),
) -> Dict[str, Any]:
    """
    Get health status per service.
    """
    since = datetime.utcnow() - timedelta(hours=hours)

    query = (
        select(
            LogEntry.service,
            func.count(LogEntry.id).label("total"),
            func.count(LogEntry.id).filter(LogEntry.level == "ERROR").label("errors"),
            func.count(LogEntry.id).filter(LogEntry.is_anomaly == True).label("anomalies"),
            func.avg(LogEntry.anomaly_score).label("avg_anomaly_score"),
        )
        .where(LogEntry.timestamp >= since)
        .where(LogEntry.service.isnot(None))
        .group_by(LogEntry.service)
    )

    result = await db.execute(query)

    services = []
    for row in result.all():
        total = row[1] or 1
        error_rate = (row[2] or 0) / total * 100
        anomaly_rate = (row[3] or 0) / total * 100
        avg_score = row[4] or 0

        # Determine health status
        if error_rate > 10 or anomaly_rate > 20 or avg_score > 0.8:
            status = "critical"
        elif error_rate > 5 or anomaly_rate > 10 or avg_score > 0.6:
            status = "warning"
        elif error_rate > 1 or anomaly_rate > 5:
            status = "degraded"
        else:
            status = "healthy"

        services.append({
            "service": row[0],
            "status": status,
            "total_logs": total,
            "error_count": row[2] or 0,
            "error_rate": round(error_rate, 2),
            "anomaly_count": row[3] or 0,
            "anomaly_rate": round(anomaly_rate, 2),
            "avg_anomaly_score": round(avg_score, 3) if avg_score else 0,
        })

    # Sort by status severity
    status_order = {"critical": 0, "warning": 1, "degraded": 2, "healthy": 3}
    services.sort(key=lambda x: status_order.get(x["status"], 4))

    return {
        "period_hours": hours,
        "services": services,
    }

