"""
Application configuration settings.
Loads configuration from environment variables with sensible defaults.
"""

from functools import lru_cache
from typing import List, Union

from pydantic import Field, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Application settings loaded from environment variables."""

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        case_sensitive=False,
        extra="ignore",
    )

    # Application
    app_name: str = "AI Log Analyzer"
    app_env: str = "development"
    debug: bool = False
    secret_key: str = Field(default="change-me-in-production")

    # Kafka
    kafka_bootstrap_servers: str = "localhost:9092"
    kafka_consumer_group: str = "log-analyzer-group"
    kafka_raw_logs_topic: str = "raw-logs"
    kafka_parsed_logs_topic: str = "parsed-logs"
    kafka_anomalies_topic: str = "anomalies"
    kafka_alerts_topic: str = "alerts"

    # Database
    database_url: str = "postgresql+asyncpg://postgres:password@localhost:5432/log_analyzer"
    database_pool_size: int = 20
    database_max_overflow: int = 10

    # Redis
    redis_url: str = "redis://localhost:6379/0"
    redis_cache_ttl: int = 3600

    # Elasticsearch
    elasticsearch_url: str = "http://localhost:9200"
    elasticsearch_index_prefix: str = "logs"

    # ML Models
    anomaly_detection_threshold: float = 0.85
    anomaly_model_path: str = "models/anomaly_detector.joblib"
    prediction_model_path: str = "models/incident_predictor.pt"
    pattern_model_path: str = "models/pattern_recognizer.joblib"
    prediction_horizon_hours: int = 24
    prediction_confidence_threshold: float = 0.7
    log_embedding_model: str = "all-MiniLM-L6-v2"
    max_log_length: int = 512

    # Alerting
    slack_webhook_url: str = ""
    slack_channel: str = "#alerts"
    smtp_host: str = "smtp.gmail.com"
    smtp_port: int = 587
    smtp_user: str = ""
    smtp_password: str = ""
    alert_email_from: str = ""
    alert_email_to: str = ""
    alert_webhook_url: str = ""
    alert_severity_critical_threshold: float = 0.95
    alert_severity_high_threshold: float = 0.85
    alert_severity_medium_threshold: float = 0.7

    # API
    api_host: str = "0.0.0.0"
    api_port: int = 8000
    api_workers: int = 4
    cors_origins: List[str] = ["http://localhost:3000", "http://localhost:8080"]

    # Rate Limiting
    rate_limit_requests: int = 100
    rate_limit_window_seconds: int = 60

    # Logging
    log_level: str = "INFO"
    log_format: str = "json"
    log_file: str = "logs/app.log"

    # Monitoring
    prometheus_enabled: bool = True
    prometheus_port: int = 9090

    @field_validator("cors_origins", mode="before")
    @classmethod
    def parse_cors_origins(cls, v: Union[str, List[str]]) -> List[str]:
        """Parse CORS origins from string or list."""
        if isinstance(v, str):
            import json

            try:
                return json.loads(v)
            except json.JSONDecodeError:
                return [origin.strip() for origin in v.split(",")]
        return v

    @property
    def is_production(self) -> bool:
        """Check if running in production environment."""
        return self.app_env.lower() == "production"

    @property
    def is_development(self) -> bool:
        """Check if running in development environment."""
        return self.app_env.lower() == "development"


@lru_cache
def get_settings() -> Settings:
    """Get cached settings instance."""
    return Settings()


# Convenience instance
settings = get_settings()

