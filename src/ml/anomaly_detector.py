"""
Anomaly detection for log analysis.
Uses multiple algorithms to detect unusual log patterns.
"""

import logging
import os
from typing import Any, Dict, List, Optional, Tuple

import joblib
import numpy as np
from sklearn.ensemble import IsolationForest
from sklearn.preprocessing import StandardScaler
from sklearn.svm import OneClassSVM

from src.config.settings import settings
from src.ml.feature_extractor import LogFeatureExtractor, get_feature_extractor

logger = logging.getLogger(__name__)


class AnomalyDetector:
    """
    Multi-model anomaly detector for log entries.

    Uses ensemble of:
    - Isolation Forest for tree-based anomaly detection
    - One-Class SVM for boundary-based detection

    The final score is a weighted combination of individual model scores.
    """

    def __init__(
        self,
        threshold: float = None,
        contamination: float = 0.1,
        use_ensemble: bool = True,
    ):
        """
        Initialize the anomaly detector.

        Args:
            threshold: Anomaly score threshold (0-1). If None, uses config.
            contamination: Expected proportion of anomalies in training data
            use_ensemble: Whether to use ensemble of models
        """
        self.threshold = threshold or settings.anomaly_detection_threshold
        self.contamination = contamination
        self.use_ensemble = use_ensemble

        # Models
        self._isolation_forest: Optional[IsolationForest] = None
        self._one_class_svm: Optional[OneClassSVM] = None
        self._scaler: Optional[StandardScaler] = None

        # Feature extractor
        self._feature_extractor: Optional[LogFeatureExtractor] = None

        # Model weights for ensemble
        self._model_weights = {
            "isolation_forest": 0.6,
            "one_class_svm": 0.4,
        }

        # Training state
        self._is_trained = False
        self._feature_names: List[str] = []

    @property
    def feature_extractor(self) -> LogFeatureExtractor:
        """Get the feature extractor."""
        if self._feature_extractor is None:
            self._feature_extractor = get_feature_extractor()
        return self._feature_extractor

    def train(
        self,
        log_entries: List[Dict[str, Any]],
        include_embeddings: bool = True,
    ) -> Dict[str, Any]:
        """
        Train the anomaly detection models.

        Args:
            log_entries: List of parsed log entries for training
            include_embeddings: Whether to include text embeddings

        Returns:
            Training metrics
        """
        logger.info(f"Training anomaly detector on {len(log_entries)} log entries")

        # Extract features
        features_list = self.feature_extractor.extract_batch_features(
            log_entries, include_embedding=include_embeddings
        )

        # Build feature matrix
        X, feature_names = self._build_feature_matrix(features_list)
        self._feature_names = feature_names

        logger.info(f"Feature matrix shape: {X.shape}")

        # Initialize and fit scaler
        self._scaler = StandardScaler()
        X_scaled = self._scaler.fit_transform(X)

        # Train Isolation Forest
        self._isolation_forest = IsolationForest(
            contamination=self.contamination,
            n_estimators=100,
            max_samples="auto",
            random_state=42,
            n_jobs=-1,
        )
        self._isolation_forest.fit(X_scaled)
        logger.info("Isolation Forest trained")

        # Train One-Class SVM (on subset for speed if large dataset)
        if len(X_scaled) > 10000:
            indices = np.random.choice(len(X_scaled), 10000, replace=False)
            X_svm = X_scaled[indices]
        else:
            X_svm = X_scaled

        self._one_class_svm = OneClassSVM(
            kernel="rbf",
            nu=self.contamination,
            gamma="scale",
        )
        self._one_class_svm.fit(X_svm)
        logger.info("One-Class SVM trained")

        self._is_trained = True

        # Calculate training metrics
        scores = self._predict_scores(X_scaled)
        anomaly_count = np.sum(scores > self.threshold)

        metrics = {
            "samples_trained": len(X),
            "features_used": len(feature_names),
            "anomalies_in_training": int(anomaly_count),
            "anomaly_ratio": float(anomaly_count / len(X)),
            "threshold": self.threshold,
            "score_mean": float(np.mean(scores)),
            "score_std": float(np.std(scores)),
        }

        logger.info(f"Training complete: {metrics}")
        return metrics

    def predict(
        self,
        log_entry: Dict[str, Any],
        include_embedding: bool = True,
    ) -> Dict[str, Any]:
        """
        Predict anomaly score for a single log entry.

        Args:
            log_entry: Parsed log entry

        Returns:
            Dictionary with anomaly score and details
        """
        if not self._is_trained:
            raise RuntimeError("Model not trained. Call train() first or load a model.")

        # Extract features
        features = self.feature_extractor.extract_features(
            log_entry, include_embedding=include_embedding
        )

        # Build feature vector
        X = self._features_to_vector(features)
        X_scaled = self._scaler.transform(X.reshape(1, -1))

        # Get anomaly score
        score = self._predict_scores(X_scaled)[0]
        is_anomaly = score > self.threshold

        result = {
            "anomaly_score": float(score),
            "is_anomaly": bool(is_anomaly),
            "threshold": self.threshold,
        }

        # Add individual model scores if using ensemble
        if self.use_ensemble:
            if_score = self._normalize_score(
                -self._isolation_forest.score_samples(X_scaled)[0]
            )
            svm_score = self._normalize_score(
                -self._one_class_svm.decision_function(X_scaled)[0]
            )
            result["model_scores"] = {
                "isolation_forest": float(if_score),
                "one_class_svm": float(svm_score),
            }

        return result

    def predict_batch(
        self,
        log_entries: List[Dict[str, Any]],
        include_embedding: bool = True,
    ) -> List[Dict[str, Any]]:
        """Predict anomaly scores for multiple log entries."""
        if not self._is_trained:
            raise RuntimeError("Model not trained. Call train() first or load a model.")

        # Extract features
        features_list = self.feature_extractor.extract_batch_features(
            log_entries, include_embedding=include_embedding
        )

        # Build feature matrix
        X, _ = self._build_feature_matrix(features_list)
        X_scaled = self._scaler.transform(X)

        # Get scores
        scores = self._predict_scores(X_scaled)

        results = []
        for score in scores:
            results.append({
                "anomaly_score": float(score),
                "is_anomaly": bool(score > self.threshold),
                "threshold": self.threshold,
            })

        return results

    def _predict_scores(self, X_scaled: np.ndarray) -> np.ndarray:
        """Get anomaly scores from ensemble."""
        if self.use_ensemble:
            # Get scores from both models
            if_scores = -self._isolation_forest.score_samples(X_scaled)
            svm_scores = -self._one_class_svm.decision_function(X_scaled)

            # Normalize scores to 0-1 range
            if_scores_norm = self._normalize_score(if_scores)
            svm_scores_norm = self._normalize_score(svm_scores)

            # Weighted average
            scores = (
                self._model_weights["isolation_forest"] * if_scores_norm +
                self._model_weights["one_class_svm"] * svm_scores_norm
            )
        else:
            # Use only Isolation Forest
            scores = -self._isolation_forest.score_samples(X_scaled)
            scores = self._normalize_score(scores)

        return scores

    def _normalize_score(self, scores: np.ndarray) -> np.ndarray:
        """Normalize scores to 0-1 range using sigmoid-like transformation."""
        # Center around median and scale
        median = np.median(scores)
        mad = np.median(np.abs(scores - median)) + 1e-10
        normalized = (scores - median) / (2 * mad)
        # Apply sigmoid
        return 1 / (1 + np.exp(-normalized))

    def _build_feature_matrix(
        self,
        features_list: List[Dict[str, Any]],
    ) -> Tuple[np.ndarray, List[str]]:
        """Build feature matrix from list of feature dictionaries."""
        if not features_list:
            return np.array([]), []

        # Get all feature names (excluding embeddings handled separately)
        first_features = features_list[0]
        embedding = first_features.get("embedding", [])
        feature_names = sorted(
            k for k in first_features.keys()
            if k not in ("embedding", "embedding_norm")
        )

        # Add embedding dimensions
        embedding_names = [f"embedding_{i}" for i in range(len(embedding))]
        all_names = feature_names + ["embedding_norm"] + embedding_names

        # Build matrix
        rows = []
        for features in features_list:
            row = [features.get(name, 0) for name in feature_names]
            row.append(features.get("embedding_norm", 0))
            row.extend(features.get("embedding", [0] * len(embedding)))
            rows.append(row)

        return np.array(rows), all_names

    def _features_to_vector(self, features: Dict[str, Any]) -> np.ndarray:
        """Convert feature dictionary to vector using stored feature names."""
        embedding = features.get("embedding", [])
        values = []

        for name in self._feature_names:
            if name.startswith("embedding_"):
                idx = int(name.split("_")[1])
                values.append(embedding[idx] if idx < len(embedding) else 0)
            else:
                values.append(features.get(name, 0))

        return np.array(values)

    def save(self, path: Optional[str] = None) -> str:
        """Save the trained model to disk."""
        if not self._is_trained:
            raise RuntimeError("Cannot save untrained model")

        path = path or settings.anomaly_model_path
        os.makedirs(os.path.dirname(path) or ".", exist_ok=True)

        model_data = {
            "isolation_forest": self._isolation_forest,
            "one_class_svm": self._one_class_svm,
            "scaler": self._scaler,
            "feature_names": self._feature_names,
            "threshold": self.threshold,
            "model_weights": self._model_weights,
        }

        joblib.dump(model_data, path)
        logger.info(f"Model saved to {path}")
        return path

    def load(self, path: Optional[str] = None) -> None:
        """Load a trained model from disk."""
        path = path or settings.anomaly_model_path

        if not os.path.exists(path):
            raise FileNotFoundError(f"Model file not found: {path}")

        model_data = joblib.load(path)

        self._isolation_forest = model_data["isolation_forest"]
        self._one_class_svm = model_data["one_class_svm"]
        self._scaler = model_data["scaler"]
        self._feature_names = model_data["feature_names"]
        self.threshold = model_data["threshold"]
        self._model_weights = model_data["model_weights"]
        self._is_trained = True

        logger.info(f"Model loaded from {path}")


# Singleton instance
_detector_instance: Optional[AnomalyDetector] = None


def get_anomaly_detector() -> AnomalyDetector:
    """Get or create the anomaly detector singleton."""
    global _detector_instance
    if _detector_instance is None:
        _detector_instance = AnomalyDetector()

        # Try to load pre-trained model
        if os.path.exists(settings.anomaly_model_path):
            try:
                _detector_instance.load()
            except Exception as e:
                logger.warning(f"Could not load pre-trained model: {e}")

    return _detector_instance

