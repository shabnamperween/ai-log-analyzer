"""
Log producer for ingesting logs into Kafka.
Provides utilities for sending logs from various sources.
"""

import asyncio
import logging
import sys
from datetime import datetime
from pathlib import Path
from typing import Any, AsyncIterator, Dict, List, Optional
from uuid import uuid4
import re

from src.config.settings import settings
from src.utils.kafka_client import KafkaProducerClient

logging.basicConfig(
    level=getattr(logging, settings.log_level),
    format="%(asctime)s - %(name)s - %(levelname)s - %(message)s",
)
logger = logging.getLogger(__name__)


class LogProducer:
    """
    Produces log messages to Kafka for processing.

    Supports:
    - Direct log ingestion
    - File tailing
    - Batch ingestion
    """

    def __init__(
        self,
        source: str = "default",
        metadata: Optional[Dict[str, Any]] = None,
    ):
        """
        Initialize the log producer.

        Args:
            source: Source identifier for logs
            metadata: Additional metadata to attach to logs
        """
        self.source = source
        self.metadata = metadata or {}
        self._producer = KafkaProducerClient()
        self._started = False

    async def start(self) -> None:
        """Start the producer."""
        if not self._started:
            await self._producer.start()
            self._started = True
            logger.info(f"Log producer started for source: {self.source}")

    async def stop(self) -> None:
        """Stop the producer."""
        if self._started:
            await self._producer.stop()
            self._started = False
            logger.info(f"Log producer stopped for source: {self.source}")

    async def send_log(
        self,
        message: str,
        level: str = "INFO",
        timestamp: Optional[datetime] = None,
        extra: Optional[Dict[str, Any]] = None,
    ) -> None:
        """
        Send a single log message.

        Args:
            message: Log message content
            level: Log level (DEBUG, INFO, WARNING, ERROR, CRITICAL)
            timestamp: Log timestamp (defaults to now)
            extra: Additional fields to include
        """
        if not self._started:
            await self.start()

        log_entry = {
            "id": str(uuid4()),
            "timestamp": (timestamp or datetime.utcnow()).isoformat(),
            "source": self.source,
            "level": level.upper(),
            "raw_log": message,
            "message": message,
            "metadata": {
                **self.metadata,
                **(extra or {}),
            },
        }

        await self._producer.send(
            topic=settings.kafka_raw_logs_topic,
            value=log_entry,
            key=self.source,
        )

    async def send_raw_log(self, raw_log: str) -> None:
        """Send a raw log line for parsing."""
        if not self._started:
            await self.start()

        log_entry = {
            "id": str(uuid4()),
            "timestamp": datetime.utcnow().isoformat(),
            "source": self.source,
            "raw_log": raw_log,
            "metadata": self.metadata,
        }

        await self._producer.send(
            topic=settings.kafka_raw_logs_topic,
            value=log_entry,
            key=self.source,
        )

    async def send_batch(self, logs: List[str]) -> int:
        """
        Send multiple log lines.

        Args:
            logs: List of raw log lines

        Returns:
            Number of logs sent
        """
        if not self._started:
            await self.start()

        count = 0
        for log in logs:
            if log.strip():
                await self.send_raw_log(log)
                count += 1

        return count

    async def tail_file(
        self,
        file_path: str,
        follow: bool = True,
        from_beginning: bool = False,
    ) -> None:
        """
        Tail a log file and send to Kafka.

        Args:
            file_path: Path to log file
            follow: Keep following file for new lines
            from_beginning: Start from beginning of file
        """
        if not self._started:
            await self.start()

        path = Path(file_path)
        if not path.exists():
            raise FileNotFoundError(f"Log file not found: {file_path}")

        logger.info(f"Tailing file: {file_path}")

        with open(path, "r") as f:
            if not from_beginning:
                f.seek(0, 2)  # Go to end of file

            while True:
                line = f.readline()
                if line:
                    await self.send_raw_log(line.rstrip("\n"))
                elif follow:
                    await asyncio.sleep(0.1)
                else:
                    break

    async def ingest_file(self, file_path: str) -> int:
        """
        Ingest an entire log file.

        Args:
            file_path: Path to log file

        Returns:
            Number of logs ingested
        """
        if not self._started:
            await self.start()

        path = Path(file_path)
        if not path.exists():
            raise FileNotFoundError(f"Log file not found: {file_path}")

        logger.info(f"Ingesting file: {file_path}")

        count = 0
        with open(path, "r") as f:
            for line in f:
                stripped = line.rstrip("\n")
                if stripped:
                    await self.send_raw_log(stripped)
                    count += 1

                    if count % 1000 == 0:
                        logger.info(f"Ingested {count} logs from {file_path}")

        logger.info(f"Finished ingesting {count} logs from {file_path}")
        return count


class SampleLogGenerator:
    """Generates sample logs for testing and demonstration."""

    LOG_TEMPLATES = [
        ("INFO", "Request processed successfully in {duration}ms"),
        ("INFO", "User {user_id} logged in from {ip}"),
        ("INFO", "Cache hit for key: {key}"),
        ("DEBUG", "Processing request: {request_id}"),
        ("WARNING", "High memory usage: {memory}%"),
        ("WARNING", "Slow query detected: {query} took {duration}ms"),
        ("ERROR", "Connection refused to {host}:{port}"),
        ("ERROR", "Failed to process request {request_id}: {error}"),
        ("ERROR", "Database connection timeout after {timeout}ms"),
        ("CRITICAL", "Service {service} is not responding"),
        ("CRITICAL", "Out of memory error in {component}"),
    ]

    def __init__(self, source: str = "sample-generator"):
        self.source = source
        self.producer = LogProducer(source=source)

    async def generate(
        self,
        count: int = 100,
        rate: float = 10.0,  # logs per second
        error_rate: float = 0.1,  # proportion of error logs
    ) -> int:
        """
        Generate sample logs.

        Args:
            count: Number of logs to generate
            rate: Logs per second
            error_rate: Proportion of error/critical logs

        Returns:
            Number of logs generated
        """
        import random

        await self.producer.start()

        interval = 1.0 / rate
        generated = 0

        try:
            for i in range(count):
                # Select template based on error rate
                if random.random() < error_rate:
                    templates = [t for t in self.LOG_TEMPLATES if t[0] in ("ERROR", "CRITICAL")]
                else:
                    templates = [t for t in self.LOG_TEMPLATES if t[0] not in ("ERROR", "CRITICAL")]

                level, template = random.choice(templates)

                # Generate random values
                values = {
                    "duration": random.randint(10, 5000),
                    "user_id": f"user_{random.randint(1000, 9999)}",
                    "ip": f"192.168.{random.randint(1, 255)}.{random.randint(1, 255)}",
                    "key": f"cache_key_{random.randint(1, 100)}",
                    "request_id": str(uuid4())[:8],
                    "memory": random.randint(70, 99),
                    "query": f"SELECT * FROM table_{random.randint(1, 10)}",
                    "host": f"service-{random.randint(1, 5)}.internal",
                    "port": random.choice([5432, 6379, 8080, 9200]),
                    "error": random.choice(["timeout", "connection_refused", "invalid_request"]),
                    "timeout": random.randint(5000, 30000),
                    "service": f"service-{random.randint(1, 5)}",
                    "component": random.choice(["cache", "db", "api", "worker"]),
                }

                message = template.format(**values)
                await self.producer.send_log(message, level=level)

                generated += 1
                await asyncio.sleep(interval)

                if generated % 100 == 0:
                    logger.info(f"Generated {generated}/{count} logs")

        finally:
            await self.producer.stop()

        logger.info(f"Generated {generated} sample logs")
        return generated


async def main():
    """Main entry point for log producer."""
    import argparse

    parser = argparse.ArgumentParser(description="Log Producer")
    parser.add_argument("--file", help="Log file to ingest")
    parser.add_argument("--tail", help="Log file to tail")
    parser.add_argument("--generate", type=int, help="Generate N sample logs")
    parser.add_argument("--source", default="cli", help="Source identifier")
    parser.add_argument("--rate", type=float, default=10.0, help="Logs per second")

    args = parser.parse_args()

    if args.generate:
        generator = SampleLogGenerator(source=args.source)
        await generator.generate(count=args.generate, rate=args.rate)

    elif args.file:
        producer = LogProducer(source=args.source)
        await producer.ingest_file(args.file)
        await producer.stop()

    elif args.tail:
        producer = LogProducer(source=args.source)
        try:
            await producer.tail_file(args.tail, follow=True)
        except KeyboardInterrupt:
            pass
        finally:
            await producer.stop()

    else:
        parser.print_help()


if __name__ == "__main__":
    try:
        asyncio.run(main())
    except KeyboardInterrupt:
        logger.info("Shutting down...")
        sys.exit(0)

