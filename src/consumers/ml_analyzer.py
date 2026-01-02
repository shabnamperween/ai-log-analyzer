"""
ML analyzer Kafka consumer.
Consumes parsed logs, runs ML analysis, and produces anomalies.
"""

import asyncio
import logging
import signal
import sys
from datetime import datetime
from typing import Any, Dict, List
from uuid import uuid4

from src.config.settings import settings
from src.ml.anomaly_detector import get_anomaly_detector
from src.ml.pattern_recognizer import get_pattern_recognizer
from src.utils.kafka_client import KafkaConsumerClient, KafkaProducerClient

logging.basicConfig(
    level=getattr(logging, settings.log_level),
    format="%(asctime)s - %(name)s - %(levelname)s - %(message)s",
)
logger = logging.getLogger(__name__)


class MLAnalyzerConsumer:
    """
    Kafka consumer that runs ML analysis on parsed logs.

    Pipeline: parsed-logs topic -> analyze -> anomalies topic
    """

    def __init__(self, batch_size: int = 50, batch_timeout: float = 1.0):
        """
        Initialize the ML analyzer consumer.

        Args:
            batch_size: Number of logs to batch before analysis
            batch_timeout: Maximum time to wait for batch fill (seconds)
        """
        self.batch_size = batch_size
        self.batch_timeout = batch_timeout

        self.consumer = KafkaConsumerClient(
            topics=[settings.kafka_parsed_logs_topic],
            group_id=f"{settings.kafka_consumer_group}-ml-analyzer",
        )
        self.producer = KafkaProducerClient()

        self._anomaly_detector = None
        self._pattern_recognizer = None

        self._running = False
        self._batch: List[Dict[str, Any]] = []
        self._batch_lock = asyncio.Lock()
        self._last_batch_time = datetime.utcnow()

        self._stats = {
            "analyzed": 0,
            "anomalies_detected": 0,
            "errors": 0,
        }

    @property
    def anomaly_detector(self):
        """Lazy load anomaly detector."""
        if self._anomaly_detector is None:
            self._anomaly_detector = get_anomaly_detector()
        return self._anomaly_detector

    @property
    def pattern_recognizer(self):
        """Lazy load pattern recognizer."""
        if self._pattern_recognizer is None:
            self._pattern_recognizer = get_pattern_recognizer()
        return self._pattern_recognizer

    async def start(self) -> None:
        """Start the consumer."""
        logger.info("Starting ML analyzer consumer...")

        await self.producer.start()
        await self.consumer.start()

        self._running = True

        # Start batch processor
        batch_task = asyncio.create_task(self._batch_processor())

        logger.info(
            f"ML analyzer consumer started. "
            f"Consuming from: {settings.kafka_parsed_logs_topic}"
        )

        try:
            async for message in self.consumer.consume():
                if not self._running:
                    break
                await self._add_to_batch(message)
        except asyncio.CancelledError:
            logger.info("Consumer cancelled")
        finally:
            batch_task.cancel()
            await self.stop()

    async def stop(self) -> None:
        """Stop the consumer."""
        self._running = False

        # Process remaining batch
        if self._batch:
            await self._process_batch()

        await self.consumer.stop()
        await self.producer.stop()
        logger.info(f"ML analyzer consumer stopped. Stats: {self._stats}")

    async def _add_to_batch(self, message: Dict[str, Any]) -> None:
        """Add a message to the batch."""
        async with self._batch_lock:
            self._batch.append(message)

            if len(self._batch) >= self.batch_size:
                await self._process_batch()

    async def _batch_processor(self) -> None:
        """Periodically process batches based on timeout."""
        while self._running:
            await asyncio.sleep(self.batch_timeout)

            async with self._batch_lock:
                if self._batch and (
                    datetime.utcnow() - self._last_batch_time
                ).total_seconds() > self.batch_timeout:
                    await self._process_batch()

    async def _process_batch(self) -> None:
        """Process a batch of logs."""
        if not self._batch:
            return

        batch = self._batch
        self._batch = []
        self._last_batch_time = datetime.utcnow()

        try:
            # Extract log entries
            log_entries = [
                {
                    "message": msg["value"].get("message", ""),
                    "timestamp": msg["value"].get("timestamp"),
                    "level": msg["value"].get("level", "UNKNOWN"),
                    "source": msg["value"].get("source"),
                    "service": msg["value"].get("service"),
                    "hostname": msg["value"].get("hostname"),
                    "parsed_fields": msg["value"].get("parsed_fields", {}),
                    "original": msg["value"],
                }
                for msg in batch
            ]

            # Run anomaly detection
            try:
                anomaly_results = self.anomaly_detector.predict_batch(log_entries)
            except RuntimeError:
                # Model not trained - skip anomaly detection
                logger.warning("Anomaly detector not trained, skipping")
                anomaly_results = [{"anomaly_score": 0, "is_anomaly": False}] * len(
                    log_entries
                )

            # Run pattern recognition
            try:
                pattern_results = self.pattern_recognizer.predict_batch(log_entries)
            except RuntimeError:
                # Model not trained - skip pattern recognition
                logger.warning("Pattern recognizer not trained, skipping")
                pattern_results = [{"cluster_id": -1, "pattern_id": "unknown"}] * len(
                    log_entries
                )

            # Process results
            for entry, anomaly, pattern in zip(
                log_entries, anomaly_results, pattern_results
            ):
                self._stats["analyzed"] += 1

                # Produce anomaly if detected
                if anomaly.get("is_anomaly", False):
                    self._stats["anomalies_detected"] += 1

                    anomaly_event = {
                        "id": str(uuid4()),
                        "timestamp": datetime.utcnow().isoformat(),
                        "log_timestamp": entry.get("timestamp"),
                        "source": entry.get("source"),
                        "service": entry.get("service"),
                        "hostname": entry.get("hostname"),
                        "level": entry.get("level"),
                        "message": entry.get("message"),
                        "anomaly_score": anomaly.get("anomaly_score"),
                        "threshold": anomaly.get("threshold"),
                        "model_scores": anomaly.get("model_scores", {}),
                        "pattern_id": pattern.get("pattern_id"),
                        "cluster_id": pattern.get("cluster_id"),
                        "is_rare_pattern": pattern.get("is_rare_pattern", False),
                        "original_log": entry.get("original"),
                    }

                    await self.producer.send(
                        topic=settings.kafka_anomalies_topic,
                        value=anomaly_event,
                        key=entry.get("source"),
                    )

            if self._stats["analyzed"] % 500 == 0:
                logger.info(
                    f"Analyzed {self._stats['analyzed']} logs, "
                    f"detected {self._stats['anomalies_detected']} anomalies"
                )

        except Exception as e:
            self._stats["errors"] += 1
            logger.error(f"Error processing batch: {e}", exc_info=True)


async def main():
    """Main entry point."""
    consumer = MLAnalyzerConsumer()

    # Setup signal handlers
    loop = asyncio.get_event_loop()

    def signal_handler():
        logger.info("Received shutdown signal")
        asyncio.create_task(consumer.stop())

    for sig in (signal.SIGTERM, signal.SIGINT):
        loop.add_signal_handler(sig, signal_handler)

    await consumer.start()


if __name__ == "__main__":
    try:
        asyncio.run(main())
    except KeyboardInterrupt:
        logger.info("Shutting down...")
        sys.exit(0)

