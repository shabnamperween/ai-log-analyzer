"""
Feature extraction for log analysis.
Converts raw log data into numerical features for ML models.
"""

import logging
import re
from datetime import datetime
from typing import Any, Dict, List, Optional, Tuple

import numpy as np
from sentence_transformers import SentenceTransformer

from src.config.settings import settings

logger = logging.getLogger(__name__)


class LogFeatureExtractor:
    """
    Extracts numerical features from parsed log entries.

    Features include:
    - Temporal features (hour, day of week, etc.)
    - Statistical features (message length, word count, etc.)
    - Semantic features (embeddings from transformer model)
    - Pattern features (regex matches for common patterns)
    """

    def __init__(
        self,
        embedding_model: Optional[str] = None,
        use_embeddings: bool = True,
    ):
        self.use_embeddings = use_embeddings
        self._embedding_model: Optional[SentenceTransformer] = None
        self._embedding_model_name = embedding_model or settings.log_embedding_model

        # Compile regex patterns for feature extraction
        self._ip_pattern = re.compile(r"\b\d{1,3}\.\d{1,3}\.\d{1,3}\.\d{1,3}\b")
        self._email_pattern = re.compile(r"\b[\w.-]+@[\w.-]+\.\w+\b")
        self._path_pattern = re.compile(r"(?:/[\w.-]+)+/?")
        self._error_pattern = re.compile(
            r"\b(error|exception|fail|fatal|critical|crash|panic)\b", re.IGNORECASE
        )
        self._warning_pattern = re.compile(
            r"\b(warn|warning|deprecated|timeout)\b", re.IGNORECASE
        )
        self._number_pattern = re.compile(r"\b\d+(?:\.\d+)?\b")
        self._uuid_pattern = re.compile(
            r"\b[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}\b",
            re.IGNORECASE,
        )
        self._stack_trace_pattern = re.compile(
            r"(?:at\s+[\w.$]+\(|Traceback|File\s+\")"
        )

    @property
    def embedding_model(self) -> SentenceTransformer:
        """Lazy load the embedding model."""
        if self._embedding_model is None:
            logger.info(f"Loading embedding model: {self._embedding_model_name}")
            self._embedding_model = SentenceTransformer(self._embedding_model_name)
        return self._embedding_model

    def extract_features(
        self,
        log_entry: Dict[str, Any],
        include_embedding: bool = True,
    ) -> Dict[str, Any]:
        """
        Extract all features from a log entry.

        Args:
            log_entry: Parsed log entry dictionary
            include_embedding: Whether to include text embeddings

        Returns:
            Dictionary of extracted features
        """
        message = log_entry.get("message", "")
        timestamp = log_entry.get("timestamp")
        level = log_entry.get("level", "UNKNOWN")

        features = {}

        # Temporal features
        if timestamp:
            if isinstance(timestamp, str):
                try:
                    timestamp = datetime.fromisoformat(timestamp.replace("Z", "+00:00"))
                except ValueError:
                    timestamp = datetime.utcnow()
            features.update(self._extract_temporal_features(timestamp))

        # Statistical features
        features.update(self._extract_statistical_features(message))

        # Pattern features
        features.update(self._extract_pattern_features(message))

        # Level features
        features.update(self._extract_level_features(level))

        # Embedding features
        if include_embedding and self.use_embeddings:
            embedding = self.get_embedding(message)
            features["embedding"] = embedding.tolist()
            features["embedding_norm"] = float(np.linalg.norm(embedding))

        return features

    def extract_batch_features(
        self,
        log_entries: List[Dict[str, Any]],
        include_embedding: bool = True,
    ) -> List[Dict[str, Any]]:
        """Extract features from multiple log entries efficiently."""
        # Extract non-embedding features
        features_list = [
            self.extract_features(entry, include_embedding=False)
            for entry in log_entries
        ]

        # Batch compute embeddings
        if include_embedding and self.use_embeddings:
            messages = [entry.get("message", "") for entry in log_entries]
            embeddings = self.get_embeddings_batch(messages)

            for features, embedding in zip(features_list, embeddings):
                features["embedding"] = embedding.tolist()
                features["embedding_norm"] = float(np.linalg.norm(embedding))

        return features_list

    def _extract_temporal_features(self, timestamp: datetime) -> Dict[str, float]:
        """Extract temporal features from timestamp."""
        return {
            "hour": timestamp.hour,
            "hour_sin": np.sin(2 * np.pi * timestamp.hour / 24),
            "hour_cos": np.cos(2 * np.pi * timestamp.hour / 24),
            "day_of_week": timestamp.weekday(),
            "day_sin": np.sin(2 * np.pi * timestamp.weekday() / 7),
            "day_cos": np.cos(2 * np.pi * timestamp.weekday() / 7),
            "day_of_month": timestamp.day,
            "month": timestamp.month,
            "is_weekend": float(timestamp.weekday() >= 5),
            "is_business_hours": float(9 <= timestamp.hour < 17),
            "is_night": float(timestamp.hour < 6 or timestamp.hour >= 22),
        }

    def _extract_statistical_features(self, message: str) -> Dict[str, float]:
        """Extract statistical features from message text."""
        words = message.split()
        chars = list(message)

        return {
            "message_length": len(message),
            "word_count": len(words),
            "avg_word_length": np.mean([len(w) for w in words]) if words else 0,
            "uppercase_ratio": sum(1 for c in chars if c.isupper()) / max(len(chars), 1),
            "digit_ratio": sum(1 for c in chars if c.isdigit()) / max(len(chars), 1),
            "special_char_ratio": sum(1 for c in chars if not c.isalnum() and not c.isspace()) / max(len(chars), 1),
            "whitespace_ratio": sum(1 for c in chars if c.isspace()) / max(len(chars), 1),
            "unique_word_ratio": len(set(words)) / max(len(words), 1),
            "line_count": message.count("\n") + 1,
        }

    def _extract_pattern_features(self, message: str) -> Dict[str, float]:
        """Extract pattern-based features from message."""
        return {
            "has_ip_address": float(bool(self._ip_pattern.search(message))),
            "has_email": float(bool(self._email_pattern.search(message))),
            "has_path": float(bool(self._path_pattern.search(message))),
            "has_error_keyword": float(bool(self._error_pattern.search(message))),
            "has_warning_keyword": float(bool(self._warning_pattern.search(message))),
            "has_uuid": float(bool(self._uuid_pattern.search(message))),
            "has_stack_trace": float(bool(self._stack_trace_pattern.search(message))),
            "number_count": len(self._number_pattern.findall(message)),
            "ip_count": len(self._ip_pattern.findall(message)),
            "path_count": len(self._path_pattern.findall(message)),
        }

    def _extract_level_features(self, level: str) -> Dict[str, float]:
        """Extract features from log level."""
        level_upper = level.upper()
        level_order = {
            "DEBUG": 0,
            "INFO": 1,
            "WARNING": 2,
            "ERROR": 3,
            "CRITICAL": 4,
            "UNKNOWN": -1,
        }

        return {
            "level_numeric": level_order.get(level_upper, -1),
            "is_debug": float(level_upper == "DEBUG"),
            "is_info": float(level_upper == "INFO"),
            "is_warning": float(level_upper == "WARNING"),
            "is_error": float(level_upper == "ERROR"),
            "is_critical": float(level_upper == "CRITICAL"),
            "is_error_or_above": float(level_upper in ("ERROR", "CRITICAL")),
        }

    def get_embedding(self, text: str) -> np.ndarray:
        """Get embedding vector for a single text."""
        # Truncate text if too long
        if len(text) > settings.max_log_length:
            text = text[: settings.max_log_length]

        return self.embedding_model.encode(text, show_progress_bar=False)

    def get_embeddings_batch(self, texts: List[str]) -> np.ndarray:
        """Get embedding vectors for multiple texts efficiently."""
        # Truncate texts
        truncated = [
            t[: settings.max_log_length] if len(t) > settings.max_log_length else t
            for t in texts
        ]

        return self.embedding_model.encode(
            truncated,
            show_progress_bar=False,
            batch_size=32,
        )

    def get_feature_vector(
        self,
        log_entry: Dict[str, Any],
        include_embedding: bool = True,
    ) -> Tuple[np.ndarray, List[str]]:
        """
        Get a flat feature vector suitable for ML models.

        Returns:
            Tuple of (feature_vector, feature_names)
        """
        features = self.extract_features(log_entry, include_embedding=include_embedding)

        # Separate embedding from other features
        embedding = features.pop("embedding", None)

        # Create ordered feature vector
        feature_names = sorted(features.keys())
        feature_values = [features[name] for name in feature_names]

        if embedding is not None:
            # Append embedding dimensions
            for i, val in enumerate(embedding):
                feature_names.append(f"embedding_{i}")
                feature_values.append(val)

        return np.array(feature_values), feature_names


# Singleton instance
_feature_extractor: Optional[LogFeatureExtractor] = None


def get_feature_extractor() -> LogFeatureExtractor:
    """Get or create the feature extractor singleton."""
    global _feature_extractor
    if _feature_extractor is None:
        _feature_extractor = LogFeatureExtractor()
    return _feature_extractor

