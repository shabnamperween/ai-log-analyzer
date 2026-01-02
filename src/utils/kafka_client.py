"""
Kafka client utilities for producing and consuming messages.
Provides async Kafka producer and consumer with proper error handling.
"""

import asyncio
import json
import logging
from datetime import datetime
from typing import Any, AsyncIterator, Callable, Dict, Optional

from aiokafka import AIOKafkaConsumer, AIOKafkaProducer
from aiokafka.errors import KafkaConnectionError, KafkaError

from src.config.settings import settings

logger = logging.getLogger(__name__)


class KafkaProducerClient:
    """Async Kafka producer with automatic reconnection."""

    def __init__(
        self,
        bootstrap_servers: Optional[str] = None,
        client_id: str = "log-analyzer-producer",
    ):
        self.bootstrap_servers = bootstrap_servers or settings.kafka_bootstrap_servers
        self.client_id = client_id
        self._producer: Optional[AIOKafkaProducer] = None
        self._lock = asyncio.Lock()

    async def start(self) -> None:
        """Start the Kafka producer."""
        async with self._lock:
            if self._producer is not None:
                return

            self._producer = AIOKafkaProducer(
                bootstrap_servers=self.bootstrap_servers,
                client_id=self.client_id,
                value_serializer=lambda v: json.dumps(v, default=str).encode("utf-8"),
                key_serializer=lambda k: k.encode("utf-8") if k else None,
                acks="all",
                enable_idempotence=True,
                max_batch_size=16384,
                linger_ms=10,
            )
            await self._producer.start()
            logger.info(
                "Kafka producer started",
                extra={"bootstrap_servers": self.bootstrap_servers},
            )

    async def stop(self) -> None:
        """Stop the Kafka producer."""
        async with self._lock:
            if self._producer is not None:
                await self._producer.stop()
                self._producer = None
                logger.info("Kafka producer stopped")

    async def send(
        self,
        topic: str,
        value: Dict[str, Any],
        key: Optional[str] = None,
        headers: Optional[Dict[str, str]] = None,
    ) -> None:
        """
        Send a message to a Kafka topic.

        Args:
            topic: Target Kafka topic
            value: Message payload (will be JSON serialized)
            key: Optional message key for partitioning
            headers: Optional message headers
        """
        if self._producer is None:
            await self.start()

        kafka_headers = None
        if headers:
            kafka_headers = [(k, v.encode("utf-8")) for k, v in headers.items()]

        try:
            await self._producer.send_and_wait(
                topic=topic,
                value=value,
                key=key,
                headers=kafka_headers,
            )
            logger.debug(f"Message sent to topic {topic}", extra={"key": key})
        except KafkaError as e:
            logger.error(f"Failed to send message to {topic}: {e}")
            raise

    async def send_batch(
        self,
        topic: str,
        messages: list[Dict[str, Any]],
    ) -> None:
        """Send multiple messages in batch."""
        if self._producer is None:
            await self.start()

        batch = self._producer.create_batch()
        for msg in messages:
            metadata = batch.append(
                key=None,
                value=json.dumps(msg, default=str).encode("utf-8"),
                timestamp=None,
            )
            if metadata is None:
                # Batch is full, send and create new batch
                await self._producer.send_batch(batch, topic)
                batch = self._producer.create_batch()
                batch.append(
                    key=None,
                    value=json.dumps(msg, default=str).encode("utf-8"),
                    timestamp=None,
                )

        if batch.record_count() > 0:
            await self._producer.send_batch(batch, topic)


class KafkaConsumerClient:
    """Async Kafka consumer with automatic reconnection and message processing."""

    def __init__(
        self,
        topics: list[str],
        group_id: Optional[str] = None,
        bootstrap_servers: Optional[str] = None,
        auto_offset_reset: str = "latest",
    ):
        self.topics = topics
        self.group_id = group_id or settings.kafka_consumer_group
        self.bootstrap_servers = bootstrap_servers or settings.kafka_bootstrap_servers
        self.auto_offset_reset = auto_offset_reset
        self._consumer: Optional[AIOKafkaConsumer] = None
        self._running = False

    async def start(self) -> None:
        """Start the Kafka consumer."""
        self._consumer = AIOKafkaConsumer(
            *self.topics,
            bootstrap_servers=self.bootstrap_servers,
            group_id=self.group_id,
            auto_offset_reset=self.auto_offset_reset,
            value_deserializer=lambda v: json.loads(v.decode("utf-8")),
            enable_auto_commit=True,
            auto_commit_interval_ms=5000,
            session_timeout_ms=30000,
            heartbeat_interval_ms=10000,
        )
        await self._consumer.start()
        self._running = True
        logger.info(
            "Kafka consumer started",
            extra={
                "topics": self.topics,
                "group_id": self.group_id,
            },
        )

    async def stop(self) -> None:
        """Stop the Kafka consumer."""
        self._running = False
        if self._consumer is not None:
            await self._consumer.stop()
            self._consumer = None
            logger.info("Kafka consumer stopped")

    async def consume(self) -> AsyncIterator[Dict[str, Any]]:
        """
        Consume messages from Kafka topics.

        Yields:
            Parsed message dictionaries
        """
        if self._consumer is None:
            await self.start()

        try:
            async for message in self._consumer:
                if not self._running:
                    break

                yield {
                    "topic": message.topic,
                    "partition": message.partition,
                    "offset": message.offset,
                    "key": message.key.decode("utf-8") if message.key else None,
                    "value": message.value,
                    "timestamp": datetime.fromtimestamp(message.timestamp / 1000),
                    "headers": dict(message.headers) if message.headers else {},
                }
        except KafkaConnectionError as e:
            logger.error(f"Kafka connection error: {e}")
            raise

    async def process_messages(
        self,
        handler: Callable[[Dict[str, Any]], Any],
        max_concurrent: int = 10,
    ) -> None:
        """
        Process messages with a handler function.

        Args:
            handler: Async function to process each message
            max_concurrent: Maximum concurrent message processing
        """
        semaphore = asyncio.Semaphore(max_concurrent)

        async def process_with_semaphore(msg: Dict[str, Any]) -> None:
            async with semaphore:
                try:
                    if asyncio.iscoroutinefunction(handler):
                        await handler(msg)
                    else:
                        handler(msg)
                except Exception as e:
                    logger.error(f"Error processing message: {e}", exc_info=True)

        tasks = []
        async for message in self.consume():
            task = asyncio.create_task(process_with_semaphore(message))
            tasks.append(task)

            # Clean up completed tasks periodically
            if len(tasks) >= max_concurrent * 2:
                done, pending = await asyncio.wait(
                    tasks, return_when=asyncio.FIRST_COMPLETED
                )
                tasks = list(pending)

        # Wait for remaining tasks
        if tasks:
            await asyncio.gather(*tasks, return_exceptions=True)


# Singleton instances
_producer_instance: Optional[KafkaProducerClient] = None


async def get_kafka_producer() -> KafkaProducerClient:
    """Get or create the Kafka producer singleton."""
    global _producer_instance
    if _producer_instance is None:
        _producer_instance = KafkaProducerClient()
        await _producer_instance.start()
    return _producer_instance


async def produce_log(log_data: Dict[str, Any], topic: Optional[str] = None) -> None:
    """
    Convenience function to produce a log message.

    Args:
        log_data: Log data to send
        topic: Target topic (defaults to raw-logs)
    """
    producer = await get_kafka_producer()
    await producer.send(
        topic=topic or settings.kafka_raw_logs_topic,
        value=log_data,
    )


async def produce_anomaly(anomaly_data: Dict[str, Any]) -> None:
    """Convenience function to produce an anomaly message."""
    producer = await get_kafka_producer()
    await producer.send(
        topic=settings.kafka_anomalies_topic,
        value=anomaly_data,
    )


async def produce_alert(alert_data: Dict[str, Any]) -> None:
    """Convenience function to produce an alert message."""
    producer = await get_kafka_producer()
    await producer.send(
        topic=settings.kafka_alerts_topic,
        value=alert_data,
    )

