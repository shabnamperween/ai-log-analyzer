"""
Incident prediction using time-series analysis and machine learning.
Predicts potential incidents before they occur.
"""

import logging
import os
from datetime import datetime, timedelta
from typing import Any, Dict, List, Optional, Tuple

import numpy as np
import torch
import torch.nn as nn
from sklearn.preprocessing import StandardScaler

from src.config.settings import settings

logger = logging.getLogger(__name__)


class LSTMPredictor(nn.Module):
    """LSTM-based time series predictor for incident forecasting."""

    def __init__(
        self,
        input_size: int,
        hidden_size: int = 64,
        num_layers: int = 2,
        dropout: float = 0.2,
    ):
        super().__init__()
        self.hidden_size = hidden_size
        self.num_layers = num_layers

        self.lstm = nn.LSTM(
            input_size=input_size,
            hidden_size=hidden_size,
            num_layers=num_layers,
            batch_first=True,
            dropout=dropout if num_layers > 1 else 0,
        )

        self.fc = nn.Sequential(
            nn.Linear(hidden_size, hidden_size // 2),
            nn.ReLU(),
            nn.Dropout(dropout),
            nn.Linear(hidden_size // 2, 1),
            nn.Sigmoid(),
        )

    def forward(self, x: torch.Tensor) -> torch.Tensor:
        """Forward pass."""
        lstm_out, _ = self.lstm(x)
        # Use last output
        last_out = lstm_out[:, -1, :]
        return self.fc(last_out)


class IncidentPredictor:
    """
    Predicts potential incidents using historical log patterns.

    Uses:
    - LSTM for time-series pattern recognition
    - Feature engineering from log statistics
    - Trend analysis for gradual degradation detection
    """

    def __init__(
        self,
        sequence_length: int = 24,  # Hours of history
        prediction_horizon: int = None,
        confidence_threshold: float = None,
    ):
        """
        Initialize the incident predictor.

        Args:
            sequence_length: Number of time windows to use as input
            prediction_horizon: Hours ahead to predict
            confidence_threshold: Minimum confidence for predictions
        """
        self.sequence_length = sequence_length
        self.prediction_horizon = prediction_horizon or settings.prediction_horizon_hours
        self.confidence_threshold = (
            confidence_threshold or settings.prediction_confidence_threshold
        )

        # Model components
        self._model: Optional[LSTMPredictor] = None
        self._scaler: Optional[StandardScaler] = None
        self._feature_names: List[str] = []

        # Training state
        self._is_trained = False
        self._device = torch.device("cuda" if torch.cuda.is_available() else "cpu")

        # Model version
        self.model_version = "1.0.0"

    @property
    def feature_names(self) -> List[str]:
        """Get the list of features used by the model."""
        if not self._feature_names:
            self._feature_names = [
                "total_logs",
                "error_count",
                "error_rate",
                "warning_count",
                "warning_rate",
                "anomaly_count",
                "anomaly_rate",
                "avg_anomaly_score",
                "max_anomaly_score",
                "unique_sources",
                "unique_services",
                "unique_patterns",
                "log_rate_change",
                "error_rate_change",
                "hour_sin",
                "hour_cos",
                "day_sin",
                "day_cos",
                "is_weekend",
                "is_business_hours",
            ]
        return self._feature_names

    def train(
        self,
        historical_stats: List[Dict[str, Any]],
        incidents: List[Dict[str, Any]],
        epochs: int = 50,
        batch_size: int = 32,
        learning_rate: float = 0.001,
    ) -> Dict[str, Any]:
        """
        Train the incident prediction model.

        Args:
            historical_stats: List of hourly log statistics
            incidents: List of historical incidents with timestamps
            epochs: Training epochs
            batch_size: Batch size for training
            learning_rate: Learning rate

        Returns:
            Training metrics
        """
        logger.info(f"Training incident predictor on {len(historical_stats)} samples")

        # Prepare training data
        X, y = self._prepare_training_data(historical_stats, incidents)

        if len(X) < self.sequence_length * 2:
            raise ValueError("Insufficient data for training")

        logger.info(f"Training data shape: X={X.shape}, y={y.shape}")

        # Initialize scaler
        self._scaler = StandardScaler()
        X_flat = X.reshape(-1, X.shape[-1])
        self._scaler.fit(X_flat)

        # Scale data
        X_scaled = self._scaler.transform(X_flat).reshape(X.shape)

        # Create sequences
        X_seq, y_seq = self._create_sequences(X_scaled, y)

        # Convert to tensors
        X_tensor = torch.FloatTensor(X_seq).to(self._device)
        y_tensor = torch.FloatTensor(y_seq).to(self._device)

        # Initialize model
        input_size = X.shape[-1]
        self._model = LSTMPredictor(input_size=input_size).to(self._device)

        # Training setup
        criterion = nn.BCELoss()
        optimizer = torch.optim.Adam(self._model.parameters(), lr=learning_rate)
        scheduler = torch.optim.lr_scheduler.ReduceLROnPlateau(
            optimizer, mode="min", patience=5, factor=0.5
        )

        # Training loop
        dataset = torch.utils.data.TensorDataset(X_tensor, y_tensor)
        loader = torch.utils.data.DataLoader(
            dataset, batch_size=batch_size, shuffle=True
        )

        best_loss = float("inf")
        losses = []

        for epoch in range(epochs):
            self._model.train()
            epoch_loss = 0

            for batch_X, batch_y in loader:
                optimizer.zero_grad()
                outputs = self._model(batch_X)
                loss = criterion(outputs.squeeze(), batch_y)
                loss.backward()
                optimizer.step()
                epoch_loss += loss.item()

            epoch_loss /= len(loader)
            losses.append(epoch_loss)
            scheduler.step(epoch_loss)

            if epoch_loss < best_loss:
                best_loss = epoch_loss

            if (epoch + 1) % 10 == 0:
                logger.info(f"Epoch {epoch + 1}/{epochs}, Loss: {epoch_loss:.4f}")

        self._is_trained = True

        # Calculate metrics
        self._model.eval()
        with torch.no_grad():
            predictions = self._model(X_tensor).squeeze().cpu().numpy()
            predicted_labels = (predictions > self.confidence_threshold).astype(int)
            actual_labels = y_seq

            # Calculate accuracy metrics
            true_positives = np.sum((predicted_labels == 1) & (actual_labels == 1))
            false_positives = np.sum((predicted_labels == 1) & (actual_labels == 0))
            true_negatives = np.sum((predicted_labels == 0) & (actual_labels == 0))
            false_negatives = np.sum((predicted_labels == 0) & (actual_labels == 1))

            precision = true_positives / max(true_positives + false_positives, 1)
            recall = true_positives / max(true_positives + false_negatives, 1)
            f1 = 2 * precision * recall / max(precision + recall, 1e-10)

        metrics = {
            "samples_trained": len(X_seq),
            "epochs": epochs,
            "final_loss": float(best_loss),
            "precision": float(precision),
            "recall": float(recall),
            "f1_score": float(f1),
            "positive_samples": int(np.sum(y_seq)),
            "negative_samples": int(len(y_seq) - np.sum(y_seq)),
        }

        logger.info(f"Training complete: {metrics}")
        return metrics

    def predict(
        self,
        recent_stats: List[Dict[str, Any]],
    ) -> Dict[str, Any]:
        """
        Predict incident probability for the next time window.

        Args:
            recent_stats: Recent log statistics (at least sequence_length windows)

        Returns:
            Prediction with confidence and details
        """
        if not self._is_trained:
            raise RuntimeError("Model not trained. Call train() first or load a model.")

        if len(recent_stats) < self.sequence_length:
            raise ValueError(
                f"Need at least {self.sequence_length} time windows, got {len(recent_stats)}"
            )

        # Use only the most recent windows
        stats = recent_stats[-self.sequence_length:]

        # Extract features
        X = np.array([self._extract_features(s) for s in stats])

        # Scale
        X_scaled = self._scaler.transform(X)
        X_seq = X_scaled.reshape(1, self.sequence_length, -1)

        # Predict
        self._model.eval()
        with torch.no_grad():
            X_tensor = torch.FloatTensor(X_seq).to(self._device)
            probability = self._model(X_tensor).item()

        # Determine prediction
        is_incident_predicted = probability > self.confidence_threshold

        # Analyze contributing factors
        factors = self._analyze_factors(stats)

        prediction_time = datetime.utcnow() + timedelta(hours=self.prediction_horizon)

        return {
            "incident_predicted": is_incident_predicted,
            "confidence": float(probability),
            "threshold": self.confidence_threshold,
            "prediction_for": prediction_time.isoformat(),
            "horizon_hours": self.prediction_horizon,
            "contributing_factors": factors,
            "model_version": self.model_version,
            "recommendation": self._get_recommendation(probability, factors),
        }

    def _prepare_training_data(
        self,
        stats: List[Dict[str, Any]],
        incidents: List[Dict[str, Any]],
    ) -> Tuple[np.ndarray, np.ndarray]:
        """Prepare training data from statistics and incidents."""
        # Sort stats by time
        sorted_stats = sorted(stats, key=lambda x: x.get("window_start", ""))

        # Extract features
        X = np.array([self._extract_features(s) for s in sorted_stats])

        # Create labels based on incidents
        y = np.zeros(len(sorted_stats))

        for incident in incidents:
            incident_time = incident.get("timestamp")
            if isinstance(incident_time, str):
                incident_time = datetime.fromisoformat(incident_time.replace("Z", "+00:00"))

            # Mark windows before incident as positive (within prediction horizon)
            for i, stat in enumerate(sorted_stats):
                window_time = stat.get("window_start")
                if isinstance(window_time, str):
                    window_time = datetime.fromisoformat(window_time.replace("Z", "+00:00"))

                time_diff = (incident_time - window_time).total_seconds() / 3600
                if 0 < time_diff <= self.prediction_horizon:
                    y[i] = 1

        return X, y

    def _create_sequences(
        self,
        X: np.ndarray,
        y: np.ndarray,
    ) -> Tuple[np.ndarray, np.ndarray]:
        """Create sequences for LSTM training."""
        X_seq = []
        y_seq = []

        for i in range(len(X) - self.sequence_length):
            X_seq.append(X[i : i + self.sequence_length])
            # Use label at the end of sequence
            y_seq.append(y[i + self.sequence_length - 1])

        return np.array(X_seq), np.array(y_seq)

    def _extract_features(self, stat: Dict[str, Any]) -> np.ndarray:
        """Extract features from a statistics dictionary."""
        total_logs = stat.get("total_logs", 0) or 1
        error_count = stat.get("error_count", 0)
        warning_count = stat.get("warning_count", 0)
        anomaly_count = stat.get("anomaly_count", 0)

        # Get timestamp for temporal features
        window_start = stat.get("window_start")
        if isinstance(window_start, str):
            try:
                window_start = datetime.fromisoformat(window_start.replace("Z", "+00:00"))
            except ValueError:
                window_start = datetime.utcnow()
        elif window_start is None:
            window_start = datetime.utcnow()

        features = [
            total_logs,
            error_count,
            error_count / total_logs,  # error_rate
            warning_count,
            warning_count / total_logs,  # warning_rate
            anomaly_count,
            anomaly_count / total_logs,  # anomaly_rate
            stat.get("avg_anomaly_score", 0) or 0,
            stat.get("max_anomaly_score", 0) or 0,
            stat.get("metrics", {}).get("unique_sources", 1) or 1,
            stat.get("metrics", {}).get("unique_services", 1) or 1,
            stat.get("unique_patterns", 1) or 1,
            stat.get("metrics", {}).get("log_rate_change", 0) or 0,
            stat.get("metrics", {}).get("error_rate_change", 0) or 0,
            np.sin(2 * np.pi * window_start.hour / 24),
            np.cos(2 * np.pi * window_start.hour / 24),
            np.sin(2 * np.pi * window_start.weekday() / 7),
            np.cos(2 * np.pi * window_start.weekday() / 7),
            float(window_start.weekday() >= 5),  # is_weekend
            float(9 <= window_start.hour < 17),  # is_business_hours
        ]

        return np.array(features)

    def _analyze_factors(self, stats: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
        """Analyze contributing factors to the prediction."""
        factors = []

        # Check error rate trend
        error_rates = [
            s.get("error_count", 0) / max(s.get("total_logs", 1), 1)
            for s in stats[-6:]  # Last 6 windows
        ]
        if len(error_rates) >= 2:
            trend = (error_rates[-1] - error_rates[0]) / max(error_rates[0], 0.01)
            if trend > 0.5:
                factors.append({
                    "factor": "error_rate_increase",
                    "description": f"Error rate increased by {trend*100:.1f}%",
                    "severity": "high" if trend > 1 else "medium",
                })

        # Check anomaly surge
        recent_anomalies = sum(s.get("anomaly_count", 0) for s in stats[-3:])
        earlier_anomalies = sum(s.get("anomaly_count", 0) for s in stats[-6:-3])
        if recent_anomalies > earlier_anomalies * 2 and recent_anomalies > 5:
            factors.append({
                "factor": "anomaly_surge",
                "description": f"Anomaly count surged from {earlier_anomalies} to {recent_anomalies}",
                "severity": "high",
            })

        # Check high anomaly scores
        max_score = max(s.get("max_anomaly_score", 0) or 0 for s in stats[-3:])
        if max_score > 0.9:
            factors.append({
                "factor": "high_anomaly_score",
                "description": f"Maximum anomaly score reached {max_score:.2f}",
                "severity": "critical",
            })

        return factors

    def _get_recommendation(
        self,
        probability: float,
        factors: List[Dict[str, Any]],
    ) -> str:
        """Generate a recommendation based on prediction."""
        if probability < 0.3:
            return "No immediate action required. Continue monitoring."
        elif probability < 0.6:
            return "Elevated risk detected. Review recent anomalies and error patterns."
        elif probability < 0.8:
            factor_str = ", ".join(f.get("factor", "") for f in factors[:3])
            return f"High incident probability. Investigate: {factor_str}. Consider preventive measures."
        else:
            return "Critical: Incident highly likely. Immediate investigation recommended. Prepare incident response."

    def save(self, path: Optional[str] = None) -> str:
        """Save the trained model."""
        if not self._is_trained:
            raise RuntimeError("Cannot save untrained model")

        path = path or settings.prediction_model_path
        os.makedirs(os.path.dirname(path) or ".", exist_ok=True)

        model_state = {
            "model_state_dict": self._model.state_dict(),
            "scaler": self._scaler,
            "feature_names": self._feature_names,
            "sequence_length": self.sequence_length,
            "prediction_horizon": self.prediction_horizon,
            "confidence_threshold": self.confidence_threshold,
            "model_version": self.model_version,
            "input_size": len(self.feature_names),
        }

        torch.save(model_state, path)
        logger.info(f"Prediction model saved to {path}")
        return path

    def load(self, path: Optional[str] = None) -> None:
        """Load a trained model."""
        path = path or settings.prediction_model_path

        if not os.path.exists(path):
            raise FileNotFoundError(f"Model file not found: {path}")

        model_state = torch.load(path, map_location=self._device)

        self._scaler = model_state["scaler"]
        self._feature_names = model_state["feature_names"]
        self.sequence_length = model_state["sequence_length"]
        self.prediction_horizon = model_state["prediction_horizon"]
        self.confidence_threshold = model_state["confidence_threshold"]
        self.model_version = model_state["model_version"]

        input_size = model_state["input_size"]
        self._model = LSTMPredictor(input_size=input_size).to(self._device)
        self._model.load_state_dict(model_state["model_state_dict"])
        self._model.eval()

        self._is_trained = True
        logger.info(f"Prediction model loaded from {path}")


# Singleton instance
_predictor_instance: Optional[IncidentPredictor] = None


def get_incident_predictor() -> IncidentPredictor:
    """Get or create the incident predictor singleton."""
    global _predictor_instance
    if _predictor_instance is None:
        _predictor_instance = IncidentPredictor()

        if os.path.exists(settings.prediction_model_path):
            try:
                _predictor_instance.load()
            except Exception as e:
                logger.warning(f"Could not load prediction model: {e}")

    return _predictor_instance

