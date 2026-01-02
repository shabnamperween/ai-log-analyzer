"""
Incident prediction API routes.
"""

from datetime import datetime, timedelta
from typing import Any, Dict, List, Optional
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field
from sqlalchemy import desc, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from src.config.settings import settings
from src.models.prediction import Prediction, PredictionOutcome, ModelMetrics
from src.utils.db import get_db

router = APIRouter()


# ============================================
# Pydantic Models
# ============================================


class PredictionFeedback(BaseModel):
    """Request model for prediction feedback."""

    outcome: str = Field(..., description="Prediction outcome")
    notes: Optional[str] = None
    user_feedback: Optional[str] = None


class ManualPredictionRequest(BaseModel):
    """Request model for manual prediction trigger."""

    source: Optional[str] = None
    service: Optional[str] = None
    hours_back: int = Field(default=24, ge=1, le=168)


# ============================================
# Routes
# ============================================


@router.get("")
async def get_predictions(
    start_time: Optional[datetime] = None,
    end_time: Optional[datetime] = None,
    prediction_type: Optional[str] = None,
    outcome: Optional[str] = None,
    source: Optional[str] = None,
    service: Optional[str] = None,
    min_confidence: float = Query(default=0.0, ge=0, le=1),
    limit: int = Query(default=50, ge=1, le=500),
    offset: int = Query(default=0, ge=0),
    db: AsyncSession = Depends(get_db),
) -> Dict[str, Any]:
    """
    Get incident predictions with filters.
    """
    query = select(Prediction)

    # Default to predictions for the next 48 hours or past 7 days
    if not start_time:
        start_time = datetime.utcnow() - timedelta(days=7)

    query = query.where(Prediction.created_at >= start_time)

    if end_time:
        query = query.where(Prediction.created_at <= end_time)
    if prediction_type:
        query = query.where(Prediction.prediction_type == prediction_type)
    if outcome:
        query = query.where(Prediction.outcome == outcome)
    if source:
        query = query.where(Prediction.source == source)
    if service:
        query = query.where(Prediction.service == service)
    if min_confidence > 0:
        query = query.where(Prediction.confidence >= min_confidence)

    # Get total count
    count_query = select(func.count()).select_from(query.subquery())
    total_result = await db.execute(count_query)
    total = total_result.scalar() or 0

    # Apply pagination and ordering
    query = query.order_by(desc(Prediction.created_at)).offset(offset).limit(limit)

    result = await db.execute(query)
    predictions = result.scalars().all()

    return {
        "total": total,
        "limit": limit,
        "offset": offset,
        "data": [p.to_dict() for p in predictions],
    }


@router.get("/active")
async def get_active_predictions(
    min_confidence: float = Query(default=0.5, ge=0, le=1),
    db: AsyncSession = Depends(get_db),
) -> Dict[str, Any]:
    """
    Get currently active (pending) predictions.
    """
    now = datetime.utcnow()

    query = (
        select(Prediction)
        .where(Prediction.outcome == PredictionOutcome.PENDING.value)
        .where(Prediction.prediction_for >= now)
        .where(Prediction.confidence >= min_confidence)
        .order_by(desc(Prediction.confidence))
    )

    result = await db.execute(query)
    predictions = result.scalars().all()

    # Group by severity
    by_severity = {"critical": [], "high": [], "medium": [], "low": []}
    for p in predictions:
        severity = p.severity_predicted
        if severity in by_severity:
            by_severity[severity].append(p.to_dict())

    return {
        "count": len(predictions),
        "by_severity": {k: len(v) for k, v in by_severity.items()},
        "predictions": [p.to_dict() for p in predictions],
    }


@router.get("/summary")
async def get_predictions_summary(
    days: int = Query(default=7, ge=1, le=30),
    db: AsyncSession = Depends(get_db),
) -> Dict[str, Any]:
    """
    Get prediction accuracy summary.
    """
    since = datetime.utcnow() - timedelta(days=days)

    # Get predictions with known outcomes
    query = (
        select(Prediction)
        .where(Prediction.created_at >= since)
        .where(Prediction.outcome != PredictionOutcome.PENDING.value)
    )

    result = await db.execute(query)
    predictions = result.scalars().all()

    # Calculate metrics
    total = len(predictions)
    confirmed = sum(1 for p in predictions if p.outcome == PredictionOutcome.CONFIRMED.value)
    false_positives = sum(
        1 for p in predictions if p.outcome == PredictionOutcome.FALSE_POSITIVE.value
    )
    prevented = sum(1 for p in predictions if p.outcome == PredictionOutcome.PREVENTED.value)

    precision = confirmed / max(confirmed + false_positives, 1)

    # Average confidence for different outcomes
    confirmed_confidence = [
        p.confidence for p in predictions if p.outcome == PredictionOutcome.CONFIRMED.value
    ]
    fp_confidence = [
        p.confidence for p in predictions if p.outcome == PredictionOutcome.FALSE_POSITIVE.value
    ]

    return {
        "period_days": days,
        "total_predictions": total,
        "confirmed": confirmed,
        "false_positives": false_positives,
        "prevented": prevented,
        "precision": round(precision, 3),
        "avg_confidence_confirmed": round(
            sum(confirmed_confidence) / max(len(confirmed_confidence), 1), 3
        ),
        "avg_confidence_false_positive": round(
            sum(fp_confidence) / max(len(fp_confidence), 1), 3
        ),
    }


@router.get("/{prediction_id}")
async def get_prediction(
    prediction_id: UUID,
    db: AsyncSession = Depends(get_db),
) -> Dict[str, Any]:
    """
    Get a specific prediction by ID.
    """
    result = await db.execute(select(Prediction).where(Prediction.id == prediction_id))
    prediction = result.scalar_one_or_none()

    if not prediction:
        raise HTTPException(status_code=404, detail="Prediction not found")

    return prediction.to_dict()


@router.post("/{prediction_id}/feedback")
async def submit_prediction_feedback(
    prediction_id: UUID,
    feedback: PredictionFeedback,
    db: AsyncSession = Depends(get_db),
) -> Dict[str, Any]:
    """
    Submit feedback for a prediction outcome.

    This helps improve model accuracy over time.
    """
    result = await db.execute(select(Prediction).where(Prediction.id == prediction_id))
    prediction = result.scalar_one_or_none()

    if not prediction:
        raise HTTPException(status_code=404, detail="Prediction not found")

    # Validate outcome
    valid_outcomes = [o.value for o in PredictionOutcome]
    if feedback.outcome not in valid_outcomes:
        raise HTTPException(
            status_code=400,
            detail=f"Invalid outcome. Must be one of: {valid_outcomes}",
        )

    prediction.outcome = feedback.outcome
    prediction.outcome_updated_at = datetime.utcnow()
    prediction.outcome_notes = feedback.notes
    prediction.user_feedback = feedback.user_feedback

    await db.commit()
    await db.refresh(prediction)

    return {
        "status": "feedback_recorded",
        "prediction_id": str(prediction_id),
        "outcome": prediction.outcome,
    }


@router.post("/trigger")
async def trigger_prediction(
    request: ManualPredictionRequest,
    db: AsyncSession = Depends(get_db),
) -> Dict[str, Any]:
    """
    Manually trigger a prediction using recent data.
    """
    from src.ml.incident_predictor import get_incident_predictor
    from src.models.log_entry import LogStatistics

    # Get recent statistics
    since = datetime.utcnow() - timedelta(hours=request.hours_back)

    query = (
        select(LogStatistics)
        .where(LogStatistics.window_start >= since)
        .order_by(LogStatistics.window_start)
    )

    if request.source:
        query = query.where(LogStatistics.source == request.source)
    if request.service:
        query = query.where(LogStatistics.service == request.service)

    result = await db.execute(query)
    stats = result.scalars().all()

    if len(stats) < 12:  # Minimum required windows
        return {
            "status": "insufficient_data",
            "message": f"Need at least 12 time windows, got {len(stats)}",
        }

    # Convert to dict format
    stats_dicts = [
        {
            "window_start": s.window_start.isoformat(),
            "total_logs": s.total_logs,
            "error_count": s.error_count,
            "warning_count": s.warning_count,
            "anomaly_count": s.anomaly_count,
            "avg_anomaly_score": s.avg_anomaly_score,
            "max_anomaly_score": s.max_anomaly_score,
            "unique_patterns": s.unique_patterns,
            "metrics": s.metrics or {},
        }
        for s in stats
    ]

    # Run prediction
    try:
        predictor = get_incident_predictor()
        prediction_result = predictor.predict(stats_dicts)

        return {
            "status": "success",
            "prediction": prediction_result,
        }
    except RuntimeError as e:
        return {
            "status": "model_not_ready",
            "message": str(e),
        }


@router.get("/model/metrics")
async def get_model_metrics(
    model_name: Optional[str] = None,
    days: int = Query(default=7, ge=1, le=30),
    db: AsyncSession = Depends(get_db),
) -> Dict[str, Any]:
    """
    Get model performance metrics over time.
    """
    since = datetime.utcnow() - timedelta(days=days)

    query = select(ModelMetrics).where(ModelMetrics.recorded_at >= since)

    if model_name:
        query = query.where(ModelMetrics.model_name == model_name)

    query = query.order_by(desc(ModelMetrics.recorded_at))

    result = await db.execute(query)
    metrics = result.scalars().all()

    return {
        "period_days": days,
        "count": len(metrics),
        "metrics": [
            {
                "model_name": m.model_name,
                "model_version": m.model_version,
                "recorded_at": m.recorded_at.isoformat(),
                "precision": m.precision,
                "recall": m.recall,
                "f1_score": m.f1_score,
                "accuracy": m.accuracy,
                "total_predictions": m.total_predictions,
            }
            for m in metrics
        ],
    }

