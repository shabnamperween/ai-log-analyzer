"""
Log management API routes.
"""

import asyncio
from datetime import datetime, timedelta
from typing import Any, Dict, List, Optional
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, WebSocket, WebSocketDisconnect
from pydantic import BaseModel, Field
from sqlalchemy import desc, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from src.config.settings import settings
from src.models.log_entry import LogEntry
from src.utils.db import get_db

router = APIRouter()

# Flag to check if Kafka is available
KAFKA_ENABLED = False  # Set to True when Kafka is running


# ============================================
# Pydantic Models
# ============================================


class LogIngestRequest(BaseModel):
    """Request model for log ingestion."""

    message: str = Field(..., min_length=1, max_length=10000)
    level: str = Field(default="INFO")
    source: str = Field(default="api")
    service: Optional[str] = None
    hostname: Optional[str] = None
    environment: Optional[str] = None
    metadata: Optional[Dict[str, Any]] = None


class LogIngestBatchRequest(BaseModel):
    """Request model for batch log ingestion."""

    logs: List[LogIngestRequest] = Field(..., min_items=1, max_items=1000)


class LogQueryParams(BaseModel):
    """Query parameters for log search."""

    start_time: Optional[datetime] = None
    end_time: Optional[datetime] = None
    level: Optional[str] = None
    source: Optional[str] = None
    service: Optional[str] = None
    search: Optional[str] = None
    is_anomaly: Optional[bool] = None
    min_anomaly_score: Optional[float] = None
    limit: int = Field(default=100, ge=1, le=1000)
    offset: int = Field(default=0, ge=0)


class LogResponse(BaseModel):
    """Response model for a log entry."""

    id: str
    timestamp: datetime
    level: str
    message: str
    source: str
    service: Optional[str]
    hostname: Optional[str]
    environment: Optional[str]
    anomaly_score: Optional[float]
    is_anomaly: bool
    pattern_id: Optional[str]
    parsed_fields: Optional[Dict[str, Any]]


# ============================================
# Routes
# ============================================


@router.post("/ingest", status_code=201)
async def ingest_log(
    request: LogIngestRequest,
    db: AsyncSession = Depends(get_db),
) -> Dict[str, Any]:
    """
    Ingest a single log entry.

    Saves directly to database (Kafka pipeline disabled for local testing).
    """
    # Create log entry directly in database
    log_entry = LogEntry(
        timestamp=datetime.utcnow(),
        source=request.source,
        hostname=request.hostname,
        service=request.service,
        environment=request.environment,
        level=request.level.upper(),
        message=request.message,
        raw_log=request.message,
        parsed_fields=request.metadata or {},
        is_anomaly=False,
        anomaly_score=0.0,
    )

    db.add(log_entry)
    await db.commit()
    await db.refresh(log_entry)

    return {
        "status": "created",
        "message": "Log saved successfully",
        "log_id": str(log_entry.id),
    }


@router.post("/ingest/batch", status_code=201)
async def ingest_logs_batch(
    request: LogIngestBatchRequest,
    db: AsyncSession = Depends(get_db),
) -> Dict[str, Any]:
    """
    Ingest multiple log entries in batch.
    """
    log_ids = []
    for log in request.logs:
        log_entry = LogEntry(
            timestamp=datetime.utcnow(),
            source=log.source,
            hostname=log.hostname,
            service=log.service,
            environment=log.environment,
            level=log.level.upper(),
            message=log.message,
            raw_log=log.message,
            parsed_fields=log.metadata or {},
            is_anomaly=False,
            anomaly_score=0.0,
        )
        db.add(log_entry)
        log_ids.append(log_entry)

    await db.commit()

    return {
        "status": "created",
        "message": f"{len(request.logs)} logs saved successfully",
    }


@router.get("")
async def get_logs(
    start_time: Optional[datetime] = None,
    end_time: Optional[datetime] = None,
    level: Optional[str] = None,
    source: Optional[str] = None,
    service: Optional[str] = None,
    search: Optional[str] = None,
    is_anomaly: Optional[bool] = None,
    min_anomaly_score: Optional[float] = None,
    limit: int = Query(default=100, ge=1, le=1000),
    offset: int = Query(default=0, ge=0),
    db: AsyncSession = Depends(get_db),
) -> Dict[str, Any]:
    """
    Query logs with filters.
    """
    query = select(LogEntry)

    # Apply filters
    if start_time:
        query = query.where(LogEntry.timestamp >= start_time)
    if end_time:
        query = query.where(LogEntry.timestamp <= end_time)
    if level:
        query = query.where(LogEntry.level == level.upper())
    if source:
        query = query.where(LogEntry.source == source)
    if service:
        query = query.where(LogEntry.service == service)
    if is_anomaly is not None:
        query = query.where(LogEntry.is_anomaly == is_anomaly)
    if min_anomaly_score is not None:
        query = query.where(LogEntry.anomaly_score >= min_anomaly_score)
    if search:
        query = query.where(LogEntry.message.ilike(f"%{search}%"))

    # Get total count
    count_query = select(func.count()).select_from(query.subquery())
    total_result = await db.execute(count_query)
    total = total_result.scalar() or 0

    # Apply pagination and ordering
    query = query.order_by(desc(LogEntry.timestamp)).offset(offset).limit(limit)

    result = await db.execute(query)
    logs = result.scalars().all()

    return {
        "total": total,
        "limit": limit,
        "offset": offset,
        "data": [log.to_dict() for log in logs],
    }


@router.get("/{log_id}")
async def get_log(
    log_id: UUID,
    db: AsyncSession = Depends(get_db),
) -> Dict[str, Any]:
    """
    Get a specific log entry by ID.
    """
    result = await db.execute(select(LogEntry).where(LogEntry.id == log_id))
    log = result.scalar_one_or_none()

    if not log:
        raise HTTPException(status_code=404, detail="Log not found")

    return log.to_dict()


@router.get("/anomalies")
async def get_anomalies(
    start_time: Optional[datetime] = None,
    end_time: Optional[datetime] = None,
    source: Optional[str] = None,
    service: Optional[str] = None,
    min_score: float = Query(default=0.8, ge=0, le=1),
    limit: int = Query(default=50, ge=1, le=500),
    db: AsyncSession = Depends(get_db),
) -> Dict[str, Any]:
    """
    Get detected anomalies.
    """
    # Default to last 24 hours
    if not start_time:
        start_time = datetime.utcnow() - timedelta(hours=24)

    query = (
        select(LogEntry)
        .where(LogEntry.is_anomaly == True)
        .where(LogEntry.anomaly_score >= min_score)
        .where(LogEntry.timestamp >= start_time)
    )

    if end_time:
        query = query.where(LogEntry.timestamp <= end_time)
    if source:
        query = query.where(LogEntry.source == source)
    if service:
        query = query.where(LogEntry.service == service)

    query = query.order_by(desc(LogEntry.anomaly_score)).limit(limit)

    result = await db.execute(query)
    anomalies = result.scalars().all()

    return {
        "count": len(anomalies),
        "data": [log.to_dict() for log in anomalies],
    }


@router.websocket("/ws/live")
async def websocket_live_logs(websocket: WebSocket):
    """
    WebSocket endpoint for real-time log streaming.
    """
    await websocket.accept()

    try:
        # In production, this would consume from Kafka
        # For now, we'll simulate with a simple message
        while True:
            # Wait for messages or send heartbeat
            try:
                data = await asyncio.wait_for(
                    websocket.receive_json(),
                    timeout=30.0,
                )

                # Handle client messages (e.g., filter changes)
                if data.get("type") == "subscribe":
                    await websocket.send_json({
                        "type": "subscribed",
                        "filters": data.get("filters", {}),
                    })

            except asyncio.TimeoutError:
                # Send heartbeat
                await websocket.send_json({"type": "heartbeat"})

    except WebSocketDisconnect:
        pass

