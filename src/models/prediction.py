"""
Incident prediction database models.
Stores predictions and their outcomes for model improvement.
"""

from datetime import datetime
from enum import Enum
from typing import Any, Dict, Optional
from uuid import uuid4

from sqlalchemy import JSON, DateTime, Float, Integer, String, Text, Boolean
from sqlalchemy.orm import Mapped, mapped_column

from src.utils.db import Base


class PredictionType(str, Enum):
    """Types of predictions the system can make."""

    INCIDENT = "incident"
    ANOMALY_SURGE = "anomaly_surge"
    ERROR_RATE_SPIKE = "error_rate_spike"
    SERVICE_DEGRADATION = "service_degradation"
    CAPACITY_ISSUE = "capacity_issue"


class PredictionOutcome(str, Enum):
    """Outcome states for predictions."""

    PENDING = "pending"
    CONFIRMED = "confirmed"
    FALSE_POSITIVE = "false_positive"
    PREVENTED = "prevented"
    UNKNOWN = "unknown"


class Prediction(Base):
    """
    Represents an incident prediction made by the ML model.

    Predictions are forward-looking assessments of potential issues.
    """

    __tablename__ = "predictions"

    id: Mapped[str] = mapped_column(
        String(36),
        primary_key=True,
        default=lambda: str(uuid4()),
    )

    # Timing
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=datetime.utcnow,
        nullable=False,
        index=True,
    )
    prediction_for: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        index=True,
    )
    horizon_hours: Mapped[int] = mapped_column(Integer, default=24)

    # Prediction details
    prediction_type: Mapped[str] = mapped_column(
        String(50),
        default=PredictionType.INCIDENT.value,
        index=True,
    )
    confidence: Mapped[float] = mapped_column(Float, nullable=False)
    severity_predicted: Mapped[str] = mapped_column(String(20), default="medium")

    # Description
    title: Mapped[str] = mapped_column(String(500), nullable=False)
    description: Mapped[Optional[str]] = mapped_column(Text)
    recommended_actions: Mapped[Optional[str]] = mapped_column(Text)

    # Context
    source: Mapped[Optional[str]] = mapped_column(String(255), index=True)
    service: Mapped[Optional[str]] = mapped_column(String(255), index=True)
    affected_components: Mapped[Optional[Dict[str, Any]]] = mapped_column(
        JSON,
        default=list,
    )

    # Model information
    model_version: Mapped[str] = mapped_column(String(50), nullable=False)
    model_type: Mapped[str] = mapped_column(String(100), nullable=False)
    features_used: Mapped[Optional[Dict[str, Any]]] = mapped_column(JSON, default=dict)

    # Outcome tracking
    outcome: Mapped[str] = mapped_column(
        String(20),
        default=PredictionOutcome.PENDING.value,
        index=True,
    )
    outcome_updated_at: Mapped[Optional[datetime]] = mapped_column(
        DateTime(timezone=True)
    )
    outcome_notes: Mapped[Optional[str]] = mapped_column(Text)

    # Feedback for model improvement
    user_feedback: Mapped[Optional[str]] = mapped_column(String(50))
    feedback_notes: Mapped[Optional[str]] = mapped_column(Text)

    # Related data
    related_alerts: Mapped[Optional[Dict[str, Any]]] = mapped_column(
        JSON,
        default=list,
    )
    supporting_evidence: Mapped[Optional[Dict[str, Any]]] = mapped_column(
        JSON,
        default=dict,
    )

    # Notification
    notification_sent: Mapped[bool] = mapped_column(Boolean, default=False)

    def __repr__(self) -> str:
        return f"<Prediction(id={self.id}, type={self.prediction_type}, confidence={self.confidence})>"

    def to_dict(self) -> Dict[str, Any]:
        """Convert prediction to dictionary."""
        return {
            "id": str(self.id),
            "created_at": self.created_at.isoformat(),
            "prediction_for": self.prediction_for.isoformat(),
            "horizon_hours": self.horizon_hours,
            "prediction_type": self.prediction_type,
            "confidence": self.confidence,
            "severity_predicted": self.severity_predicted,
            "title": self.title,
            "description": self.description,
            "recommended_actions": self.recommended_actions,
            "source": self.source,
            "service": self.service,
            "affected_components": self.affected_components,
            "model_version": self.model_version,
            "model_type": self.model_type,
            "outcome": self.outcome,
            "outcome_notes": self.outcome_notes,
            "related_alerts": self.related_alerts,
            "supporting_evidence": self.supporting_evidence,
        }


class ModelMetrics(Base):
    """
    Tracks ML model performance metrics over time.

    Used for monitoring model accuracy and triggering retraining.
    """

    __tablename__ = "model_metrics"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)

    # Model identification
    model_name: Mapped[str] = mapped_column(String(100), nullable=False, index=True)
    model_version: Mapped[str] = mapped_column(String(50), nullable=False)

    # Time window
    recorded_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=datetime.utcnow,
        index=True,
    )
    window_start: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    window_end: Mapped[datetime] = mapped_column(DateTime(timezone=True))

    # Classification metrics
    total_predictions: Mapped[int] = mapped_column(Integer, default=0)
    true_positives: Mapped[int] = mapped_column(Integer, default=0)
    false_positives: Mapped[int] = mapped_column(Integer, default=0)
    true_negatives: Mapped[int] = mapped_column(Integer, default=0)
    false_negatives: Mapped[int] = mapped_column(Integer, default=0)

    # Calculated metrics
    precision: Mapped[Optional[float]] = mapped_column(Float)
    recall: Mapped[Optional[float]] = mapped_column(Float)
    f1_score: Mapped[Optional[float]] = mapped_column(Float)
    accuracy: Mapped[Optional[float]] = mapped_column(Float)

    # Additional metrics
    avg_confidence: Mapped[Optional[float]] = mapped_column(Float)
    avg_latency_ms: Mapped[Optional[float]] = mapped_column(Float)

    # Full metrics JSON for flexibility
    detailed_metrics: Mapped[Optional[Dict[str, Any]]] = mapped_column(
        JSON,
        default=dict,
    )

    def __repr__(self) -> str:
        return f"<ModelMetrics(model={self.model_name}, version={self.model_version})>"

