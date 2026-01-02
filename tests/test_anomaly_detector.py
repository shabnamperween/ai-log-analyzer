"""Tests for anomaly detection."""

import pytest
import numpy as np
from datetime import datetime

from src.ml.anomaly_detector import AnomalyDetector
from src.ml.feature_extractor import LogFeatureExtractor


class TestLogFeatureExtractor:
    """Tests for feature extraction."""

    @pytest.fixture
    def extractor(self):
        return LogFeatureExtractor(use_embeddings=False)

    def test_extract_temporal_features(self, extractor):
        log = {
            "message": "Test message",
            "timestamp": datetime(2024, 1, 15, 14, 30, 0),
            "level": "INFO",
        }

        features = extractor.extract_features(log, include_embedding=False)

        assert "hour" in features
        assert features["hour"] == 14
        assert "day_of_week" in features
        assert "is_business_hours" in features

    def test_extract_statistical_features(self, extractor):
        log = {
            "message": "This is a test message with multiple words",
            "timestamp": datetime.now(),
            "level": "INFO",
        }

        features = extractor.extract_features(log, include_embedding=False)

        assert "message_length" in features
        assert "word_count" in features
        assert features["word_count"] == 8

    def test_extract_pattern_features(self, extractor):
        log = {
            "message": "Error from 192.168.1.1 in /var/log/app.log",
            "timestamp": datetime.now(),
            "level": "ERROR",
        }

        features = extractor.extract_features(log, include_embedding=False)

        assert features["has_ip_address"] == 1.0
        assert features["has_path"] == 1.0
        assert features["has_error_keyword"] == 1.0

    def test_extract_level_features(self, extractor):
        log = {
            "message": "Critical error occurred",
            "timestamp": datetime.now(),
            "level": "CRITICAL",
        }

        features = extractor.extract_features(log, include_embedding=False)

        assert features["is_critical"] == 1.0
        assert features["is_error_or_above"] == 1.0


class TestAnomalyDetector:
    """Tests for anomaly detection model."""

    @pytest.fixture
    def sample_logs(self):
        """Generate sample log entries for testing."""
        logs = []
        for i in range(100):
            log = {
                "message": f"Request processed successfully in {np.random.randint(10, 100)}ms",
                "timestamp": datetime.now(),
                "level": "INFO",
            }
            logs.append(log)

        # Add some anomalies
        logs.append({
            "message": "CRITICAL ERROR: Database connection failed after 30000ms timeout",
            "timestamp": datetime.now(),
            "level": "CRITICAL",
        })
        logs.append({
            "message": "OutOfMemoryError: Java heap space - Stack trace follows",
            "timestamp": datetime.now(),
            "level": "ERROR",
        })

        return logs

    def test_train_model(self, sample_logs):
        detector = AnomalyDetector(use_ensemble=False)
        detector._feature_extractor = LogFeatureExtractor(use_embeddings=False)

        metrics = detector.train(sample_logs, include_embeddings=False)

        assert "samples_trained" in metrics
        assert metrics["samples_trained"] == len(sample_logs)
        assert detector._is_trained

    def test_predict_normal_log(self, sample_logs):
        detector = AnomalyDetector(use_ensemble=False)
        detector._feature_extractor = LogFeatureExtractor(use_embeddings=False)
        detector.train(sample_logs, include_embeddings=False)

        normal_log = {
            "message": "Request processed successfully in 50ms",
            "timestamp": datetime.now(),
            "level": "INFO",
        }

        result = detector.predict(normal_log, include_embedding=False)

        assert "anomaly_score" in result
        assert "is_anomaly" in result
        assert isinstance(result["anomaly_score"], float)

    def test_predict_anomalous_log(self, sample_logs):
        detector = AnomalyDetector(threshold=0.5, use_ensemble=False)
        detector._feature_extractor = LogFeatureExtractor(use_embeddings=False)
        detector.train(sample_logs, include_embeddings=False)

        anomalous_log = {
            "message": "FATAL: System crash - kernel panic at 0xDEADBEEF - core dumped",
            "timestamp": datetime.now(),
            "level": "CRITICAL",
        }

        result = detector.predict(anomalous_log, include_embedding=False)

        # Anomalous logs should have higher scores
        assert result["anomaly_score"] > 0.3  # Some threshold

    def test_batch_prediction(self, sample_logs):
        detector = AnomalyDetector(use_ensemble=False)
        detector._feature_extractor = LogFeatureExtractor(use_embeddings=False)
        detector.train(sample_logs, include_embeddings=False)

        test_logs = sample_logs[:10]
        results = detector.predict_batch(test_logs, include_embedding=False)

        assert len(results) == 10
        assert all("anomaly_score" in r for r in results)


if __name__ == "__main__":
    pytest.main([__file__, "-v"])

