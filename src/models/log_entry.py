"""
Log entry database models.
Defines the schema for storing parsed log entries.
"""

from datetime import datetime
from enum import Enum
from typing import Any, Dict, Optional
from uuid import uuid4

from sqlalchemy import (
    JSON,
    DateTime,
    Float,
    Index,
    Integer,
    String,
    Text,
)
from sqlalchemy.orm import Mapped, mapped_column

from src.utils.db import Base


class LogLevel(str, Enum):
    """Log severity levels."""

    DEBUG = "DEBUG"
    INFO = "INFO"
    WARNING = "WARNING"
    ERROR = "ERROR"
    CRITICAL = "CRITICAL"
    UNKNOWN = "UNKNOWN"


class LogEntry(Base):
    """
    Represents a parsed log entry in the database.

    Stores both the original raw log and parsed fields for analysis.
    """

    __tablename__ = "log_entries"

    id: Mapped[str] = mapped_column(
        String(36),
        primary_key=True,
        default=lambda: str(uuid4()),
    )

    # Timestamps
    timestamp: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        index=True,
    )
    ingested_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=datetime.utcnow,
        nullable=False,
    )

    # Source information
    source: Mapped[str] = mapped_column(String(255), nullable=False, index=True)
    hostname: Mapped[Optional[str]] = mapped_column(String(255), index=True)
    service: Mapped[Optional[str]] = mapped_column(String(255), index=True)
    environment: Mapped[Optional[str]] = mapped_column(String(50), index=True)

    # Log content
    level: Mapped[str] = mapped_column(String(20), default="UNKNOWN", index=True)
    message: Mapped[str] = mapped_column(Text, nullable=False)
    raw_log: Mapped[Optional[str]] = mapped_column(Text)

    # Parsed fields (flexible JSON storage)
    parsed_fields: Mapped[Optional[Dict[str, Any]]] = mapped_column(
        JSON,
        default=dict,
    )

    # ML analysis results
    anomaly_score: Mapped[Optional[float]] = mapped_column(Float)
    is_anomaly: Mapped[bool] = mapped_column(default=False, index=True)
    cluster_id: Mapped[Optional[int]] = mapped_column(Integer, index=True)
    pattern_id: Mapped[Optional[str]] = mapped_column(String(100), index=True)

    # Embedding vector (stored as JSON array for simplicity)
    embedding: Mapped[Optional[list]] = mapped_column(JSON)

    __table_args__ = (
        Index("ix_log_entries_timestamp_source", "timestamp", "source"),
        Index("ix_log_entries_level_timestamp", "level", "timestamp"),
        Index("ix_log_entries_service_timestamp", "service", "timestamp"),
    )

    def __repr__(self) -> str:
        return f"<LogEntry(id={self.id}, timestamp={self.timestamp}, level={self.level})>"

    def to_dict(self) -> Dict[str, Any]:
        """Convert log entry to dictionary."""
        return {
            "id": str(self.id),
            "timestamp": self.timestamp.isoformat(),
            "ingested_at": self.ingested_at.isoformat(),
            "source": self.source,
            "hostname": self.hostname,
            "service": self.service,
            "environment": self.environment,
            "level": self.level,
            "message": self.message,
            "parsed_fields": self.parsed_fields,
            "anomaly_score": self.anomaly_score,
            "is_anomaly": self.is_anomaly,
            "cluster_id": self.cluster_id,
            "pattern_id": self.pattern_id,
        }


class LogStatistics(Base):
    """
    Aggregated log statistics for time windows.

    Used for trend analysis and incident prediction.
    """

    __tablename__ = "log_statistics"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)

    # Time window
    window_start: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        index=True,
    )
    window_end: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
    )
    window_size_minutes: Mapped[int] = mapped_column(Integer, default=5)

    # Source grouping
    source: Mapped[Optional[str]] = mapped_column(String(255), index=True)
    service: Mapped[Optional[str]] = mapped_column(String(255), index=True)

    # Counts
    total_logs: Mapped[int] = mapped_column(Integer, default=0)
    error_count: Mapped[int] = mapped_column(Integer, default=0)
    warning_count: Mapped[int] = mapped_column(Integer, default=0)
    anomaly_count: Mapped[int] = mapped_column(Integer, default=0)

    # Metrics
    avg_anomaly_score: Mapped[Optional[float]] = mapped_column(Float)
    max_anomaly_score: Mapped[Optional[float]] = mapped_column(Float)
    unique_patterns: Mapped[int] = mapped_column(Integer, default=0)

    # Additional metrics (JSON for flexibility)
    metrics: Mapped[Optional[Dict[str, Any]]] = mapped_column(JSON, default=dict)

    __table_args__ = (
        Index("ix_log_stats_window_source", "window_start", "source"),
        Index("ix_log_stats_window_service", "window_start", "service"),
    )

    def __repr__(self) -> str:
        return f"<LogStatistics(window_start={self.window_start}, total={self.total_logs})>"

