"""
Pattern recognition for log clustering and template extraction.
Groups similar logs and identifies recurring patterns.
"""

import logging
import os
import re
from collections import defaultdict
from typing import Any, Dict, List, Optional, Tuple

import joblib
import numpy as np
from sklearn.cluster import DBSCAN, MiniBatchKMeans
from sklearn.feature_extraction.text import TfidfVectorizer

from src.config.settings import settings
from src.ml.feature_extractor import get_feature_extractor

logger = logging.getLogger(__name__)


class PatternRecognizer:
    """
    Recognizes and clusters similar log patterns.

    Uses a combination of:
    - TF-IDF for text similarity
    - Semantic embeddings for meaning-based clustering
    - Template extraction for pattern identification
    """

    def __init__(
        self,
        n_clusters: int = 50,
        use_embeddings: bool = True,
    ):
        """
        Initialize the pattern recognizer.

        Args:
            n_clusters: Number of initial clusters for K-means
            use_embeddings: Whether to use semantic embeddings
        """
        self.n_clusters = n_clusters
        self.use_embeddings = use_embeddings

        # Models
        self._tfidf: Optional[TfidfVectorizer] = None
        self._clusterer: Optional[MiniBatchKMeans] = None
        self._dbscan: Optional[DBSCAN] = None

        # Pattern storage
        self._cluster_templates: Dict[int, str] = {}
        self._cluster_counts: Dict[int, int] = defaultdict(int)
        self._cluster_examples: Dict[int, List[str]] = defaultdict(list)

        # State
        self._is_trained = False
        self._feature_extractor = None

    @property
    def feature_extractor(self):
        """Get the feature extractor."""
        if self._feature_extractor is None:
            self._feature_extractor = get_feature_extractor()
        return self._feature_extractor

    def train(
        self,
        log_entries: List[Dict[str, Any]],
        min_cluster_size: int = 5,
    ) -> Dict[str, Any]:
        """
        Train the pattern recognizer on log entries.

        Args:
            log_entries: List of parsed log entries
            min_cluster_size: Minimum samples for a valid cluster

        Returns:
            Training metrics
        """
        logger.info(f"Training pattern recognizer on {len(log_entries)} logs")

        messages = [entry.get("message", "") for entry in log_entries]

        # Preprocess messages for pattern extraction
        processed = [self._preprocess_message(msg) for msg in messages]

        # Fit TF-IDF
        self._tfidf = TfidfVectorizer(
            max_features=5000,
            min_df=2,
            max_df=0.95,
            ngram_range=(1, 2),
            stop_words="english",
        )
        tfidf_matrix = self._tfidf.fit_transform(processed)
        logger.info(f"TF-IDF matrix shape: {tfidf_matrix.shape}")

        # Combine with embeddings if enabled
        if self.use_embeddings:
            embeddings = self.feature_extractor.get_embeddings_batch(messages)
            # Normalize embeddings
            embeddings_norm = embeddings / (
                np.linalg.norm(embeddings, axis=1, keepdims=True) + 1e-10
            )
            # Combine features (weight TF-IDF more for pattern matching)
            combined = np.hstack([
                tfidf_matrix.toarray() * 0.7,
                embeddings_norm * 0.3,
            ])
        else:
            combined = tfidf_matrix.toarray()

        # Initial clustering with K-means
        actual_clusters = min(self.n_clusters, len(messages) // 2)
        self._clusterer = MiniBatchKMeans(
            n_clusters=actual_clusters,
            random_state=42,
            batch_size=256,
            n_init=3,
        )
        initial_labels = self._clusterer.fit_predict(combined)

        # Refine with DBSCAN for outlier detection
        self._dbscan = DBSCAN(
            eps=0.5,
            min_samples=min_cluster_size,
            metric="cosine",
        )

        # Store cluster information
        for idx, (label, message) in enumerate(zip(initial_labels, messages)):
            self._cluster_counts[label] += 1
            if len(self._cluster_examples[label]) < 5:
                self._cluster_examples[label].append(message)

        # Extract templates for each cluster
        for label in set(initial_labels):
            examples = self._cluster_examples[label]
            if examples:
                self._cluster_templates[label] = self._extract_template(examples)

        self._is_trained = True

        # Compute metrics
        unique_clusters = len(set(initial_labels))
        metrics = {
            "samples_trained": len(messages),
            "clusters_found": unique_clusters,
            "avg_cluster_size": len(messages) / max(unique_clusters, 1),
            "templates_extracted": len(self._cluster_templates),
        }

        logger.info(f"Pattern recognition training complete: {metrics}")
        return metrics

    def predict(self, log_entry: Dict[str, Any]) -> Dict[str, Any]:
        """
        Predict cluster and pattern for a log entry.

        Args:
            log_entry: Parsed log entry

        Returns:
            Pattern prediction with cluster ID and template
        """
        if not self._is_trained:
            raise RuntimeError("Model not trained. Call train() first.")

        message = log_entry.get("message", "")
        processed = self._preprocess_message(message)

        # Get TF-IDF features
        tfidf_vec = self._tfidf.transform([processed])

        # Get embedding if enabled
        if self.use_embeddings:
            embedding = self.feature_extractor.get_embedding(message)
            embedding_norm = embedding / (np.linalg.norm(embedding) + 1e-10)
            combined = np.hstack([
                tfidf_vec.toarray() * 0.7,
                embedding_norm.reshape(1, -1) * 0.3,
            ])
        else:
            combined = tfidf_vec.toarray()

        # Predict cluster
        cluster_id = int(self._clusterer.predict(combined)[0])

        # Get template and similarity
        template = self._cluster_templates.get(cluster_id, "Unknown pattern")
        cluster_size = self._cluster_counts.get(cluster_id, 0)

        # Calculate distance to cluster center
        center = self._clusterer.cluster_centers_[cluster_id]
        distance = float(np.linalg.norm(combined[0] - center))

        return {
            "cluster_id": cluster_id,
            "pattern_id": f"pattern_{cluster_id}",
            "template": template,
            "cluster_size": cluster_size,
            "distance_to_center": distance,
            "is_rare_pattern": cluster_size < 10,
        }

    def predict_batch(
        self,
        log_entries: List[Dict[str, Any]],
    ) -> List[Dict[str, Any]]:
        """Predict patterns for multiple log entries."""
        if not self._is_trained:
            raise RuntimeError("Model not trained. Call train() first.")

        messages = [entry.get("message", "") for entry in log_entries]
        processed = [self._preprocess_message(msg) for msg in messages]

        # Get TF-IDF features
        tfidf_matrix = self._tfidf.transform(processed)

        # Get embeddings if enabled
        if self.use_embeddings:
            embeddings = self.feature_extractor.get_embeddings_batch(messages)
            embeddings_norm = embeddings / (
                np.linalg.norm(embeddings, axis=1, keepdims=True) + 1e-10
            )
            combined = np.hstack([
                tfidf_matrix.toarray() * 0.7,
                embeddings_norm * 0.3,
            ])
        else:
            combined = tfidf_matrix.toarray()

        # Predict clusters
        cluster_ids = self._clusterer.predict(combined)

        results = []
        for idx, cluster_id in enumerate(cluster_ids):
            cluster_id = int(cluster_id)
            template = self._cluster_templates.get(cluster_id, "Unknown pattern")
            cluster_size = self._cluster_counts.get(cluster_id, 0)

            center = self._clusterer.cluster_centers_[cluster_id]
            distance = float(np.linalg.norm(combined[idx] - center))

            results.append({
                "cluster_id": cluster_id,
                "pattern_id": f"pattern_{cluster_id}",
                "template": template,
                "cluster_size": cluster_size,
                "distance_to_center": distance,
                "is_rare_pattern": cluster_size < 10,
            })

        return results

    def _preprocess_message(self, message: str) -> str:
        """
        Preprocess message for pattern extraction.

        Replaces variable parts with placeholders to improve clustering.
        """
        # Replace common variable patterns with placeholders
        result = message

        # IP addresses
        result = re.sub(
            r"\b\d{1,3}\.\d{1,3}\.\d{1,3}\.\d{1,3}\b",
            "<IP>",
            result,
        )

        # UUIDs
        result = re.sub(
            r"\b[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}\b",
            "<UUID>",
            result,
            flags=re.IGNORECASE,
        )

        # Hex strings
        result = re.sub(r"\b0x[0-9a-fA-F]+\b", "<HEX>", result)
        result = re.sub(r"\b[0-9a-fA-F]{32,}\b", "<HASH>", result)

        # Numbers
        result = re.sub(r"\b\d+\.\d+\b", "<FLOAT>", result)
        result = re.sub(r"\b\d{5,}\b", "<NUM>", result)

        # Paths
        result = re.sub(r"(?:/[\w.-]+)+/?", "<PATH>", result)

        # Timestamps
        result = re.sub(
            r"\d{4}-\d{2}-\d{2}[T ]\d{2}:\d{2}:\d{2}",
            "<TIMESTAMP>",
            result,
        )

        # Email-like patterns
        result = re.sub(r"\b[\w.-]+@[\w.-]+\.\w+\b", "<EMAIL>", result)

        return result.strip()

    def _extract_template(self, messages: List[str]) -> str:
        """
        Extract a template pattern from a list of similar messages.

        Uses longest common subsequence approach.
        """
        if not messages:
            return ""

        if len(messages) == 1:
            return self._preprocess_message(messages[0])

        # Preprocess all messages
        processed = [self._preprocess_message(m) for m in messages]

        # Tokenize
        tokenized = [m.split() for m in processed]

        # Find common tokens
        if not tokenized:
            return processed[0]

        # Start with first message tokens
        common = tokenized[0]

        for tokens in tokenized[1:]:
            common = self._common_tokens(common, tokens)

        return " ".join(common) if common else processed[0][:100]

    def _common_tokens(
        self,
        tokens1: List[str],
        tokens2: List[str],
    ) -> List[str]:
        """Find common token sequence between two token lists."""
        result = []
        i, j = 0, 0

        while i < len(tokens1) and j < len(tokens2):
            if tokens1[i] == tokens2[j]:
                result.append(tokens1[i])
                i += 1
                j += 1
            elif tokens1[i] in tokens2[j:]:
                j = tokens2.index(tokens1[i], j)
            else:
                result.append("<*>")
                i += 1
                j += 1

        return result

    def get_pattern_statistics(self) -> Dict[str, Any]:
        """Get statistics about discovered patterns."""
        if not self._is_trained:
            return {"error": "Model not trained"}

        sorted_patterns = sorted(
            self._cluster_counts.items(),
            key=lambda x: x[1],
            reverse=True,
        )

        return {
            "total_patterns": len(self._cluster_templates),
            "top_patterns": [
                {
                    "pattern_id": f"pattern_{pid}",
                    "count": count,
                    "template": self._cluster_templates.get(pid, ""),
                }
                for pid, count in sorted_patterns[:10]
            ],
            "rare_patterns": sum(1 for c in self._cluster_counts.values() if c < 10),
        }

    def save(self, path: Optional[str] = None) -> str:
        """Save the trained model."""
        if not self._is_trained:
            raise RuntimeError("Cannot save untrained model")

        path = path or settings.pattern_model_path
        os.makedirs(os.path.dirname(path) or ".", exist_ok=True)

        model_data = {
            "tfidf": self._tfidf,
            "clusterer": self._clusterer,
            "cluster_templates": dict(self._cluster_templates),
            "cluster_counts": dict(self._cluster_counts),
            "cluster_examples": dict(self._cluster_examples),
            "n_clusters": self.n_clusters,
        }

        joblib.dump(model_data, path)
        logger.info(f"Pattern model saved to {path}")
        return path

    def load(self, path: Optional[str] = None) -> None:
        """Load a trained model."""
        path = path or settings.pattern_model_path

        if not os.path.exists(path):
            raise FileNotFoundError(f"Model file not found: {path}")

        model_data = joblib.load(path)

        self._tfidf = model_data["tfidf"]
        self._clusterer = model_data["clusterer"]
        self._cluster_templates = model_data["cluster_templates"]
        self._cluster_counts = defaultdict(int, model_data["cluster_counts"])
        self._cluster_examples = defaultdict(list, model_data["cluster_examples"])
        self.n_clusters = model_data["n_clusters"]
        self._is_trained = True

        logger.info(f"Pattern model loaded from {path}")


# Singleton instance
_recognizer_instance: Optional[PatternRecognizer] = None


def get_pattern_recognizer() -> PatternRecognizer:
    """Get or create the pattern recognizer singleton."""
    global _recognizer_instance
    if _recognizer_instance is None:
        _recognizer_instance = PatternRecognizer()

        if os.path.exists(settings.pattern_model_path):
            try:
                _recognizer_instance.load()
            except Exception as e:
                logger.warning(f"Could not load pattern model: {e}")

    return _recognizer_instance

