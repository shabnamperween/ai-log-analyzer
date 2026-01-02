"""
Log parser Kafka consumer.
Consumes raw logs, parses them, and produces parsed logs to the next topic.
"""

import asyncio
import logging
import signal
import sys
from datetime import datetime
from typing import Any, Dict

from src.config.settings import settings
from src.parsers.base import parser_registry
from src.utils.kafka_client import KafkaConsumerClient, KafkaProducerClient

# Import parsers to register them
from src.parsers import generic, json_parser, syslog, apache  # noqa: F401

logging.basicConfig(
    level=getattr(logging, settings.log_level),
    format="%(asctime)s - %(name)s - %(levelname)s - %(message)s",
)
logger = logging.getLogger(__name__)


class LogParserConsumer:
    """
    Kafka consumer that parses raw logs and produces structured logs.

    Pipeline: raw-logs topic -> parse -> parsed-logs topic
    """

    def __init__(self):
        self.consumer = KafkaConsumerClient(
            topics=[settings.kafka_raw_logs_topic],
            group_id=f"{settings.kafka_consumer_group}-parser",
        )
        self.producer = KafkaProducerClient()
        self._running = False
        self._stats = {
            "processed": 0,
            "errors": 0,
            "by_parser": {},
        }

    async def start(self) -> None:
        """Start the consumer."""
        logger.info("Starting log parser consumer...")

        await self.producer.start()
        await self.consumer.start()

        self._running = True
        logger.info(
            f"Log parser consumer started. "
            f"Consuming from: {settings.kafka_raw_logs_topic}, "
            f"Producing to: {settings.kafka_parsed_logs_topic}"
        )

        try:
            await self.consumer.process_messages(
                handler=self._process_message,
                max_concurrent=20,
            )
        except asyncio.CancelledError:
            logger.info("Consumer cancelled")
        finally:
            await self.stop()

    async def stop(self) -> None:
        """Stop the consumer."""
        self._running = False
        await self.consumer.stop()
        await self.producer.stop()
        logger.info(f"Log parser consumer stopped. Stats: {self._stats}")

    async def _process_message(self, message: Dict[str, Any]) -> None:
        """Process a single raw log message."""
        try:
            value = message.get("value", {})

            # Extract raw log
            raw_log = value.get("raw_log") or value.get("message") or str(value)
            source = value.get("source", "unknown")
            metadata = value.get("metadata", {})

            # Parse the log
            parsed = parser_registry.parse(raw_log, source=source)

            # Build output message
            output = {
                "id": value.get("id"),
                "timestamp": parsed.timestamp.isoformat(),
                "ingested_at": datetime.utcnow().isoformat(),
                "source": parsed.source,
                "hostname": parsed.hostname or metadata.get("hostname"),
                "service": parsed.service or metadata.get("service"),
                "environment": metadata.get("environment"),
                "level": parsed.level,
                "message": parsed.message,
                "raw_log": parsed.raw_log,
                "parsed_fields": parsed.parsed_fields,
                "parser_used": parsed.parser_used,
                "parse_success": parsed.parse_success,
                "kafka_metadata": {
                    "original_topic": message.get("topic"),
                    "original_partition": message.get("partition"),
                    "original_offset": message.get("offset"),
                },
            }

            # Produce to parsed logs topic
            await self.producer.send(
                topic=settings.kafka_parsed_logs_topic,
                value=output,
                key=source,
            )

            # Update stats
            self._stats["processed"] += 1
            parser_name = parsed.parser_used
            self._stats["by_parser"][parser_name] = (
                self._stats["by_parser"].get(parser_name, 0) + 1
            )

            if self._stats["processed"] % 1000 == 0:
                logger.info(f"Processed {self._stats['processed']} logs")

        except Exception as e:
            self._stats["errors"] += 1
            logger.error(f"Error processing message: {e}", exc_info=True)


async def main():
    """Main entry point."""
    consumer = LogParserConsumer()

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

