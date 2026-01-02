"""
Alerting Kafka consumer.
Consumes anomalies and sends alerts through configured channels.
"""

import asyncio
import logging
import signal
import sys
from datetime import datetime, timedelta
from typing import Any, Dict, List, Optional
from uuid import uuid4

import httpx

from src.config.settings import settings
from src.utils.kafka_client import KafkaConsumerClient

logging.basicConfig(
    level=getattr(logging, settings.log_level),
    format="%(asctime)s - %(name)s - %(levelname)s - %(message)s",
)
logger = logging.getLogger(__name__)


class AlertThrottler:
    """Throttles alerts to prevent alert fatigue."""

    def __init__(self, cooldown_seconds: int = 300):
        self.cooldown_seconds = cooldown_seconds
        self._last_alert: Dict[str, datetime] = {}

    def should_alert(self, key: str) -> bool:
        """Check if an alert should be sent for this key."""
        now = datetime.utcnow()
        last = self._last_alert.get(key)

        if last is None or (now - last).total_seconds() > self.cooldown_seconds:
            self._last_alert[key] = now
            return True

        return False

    def clear_old_entries(self) -> None:
        """Clear entries older than cooldown period."""
        now = datetime.utcnow()
        cutoff = now - timedelta(seconds=self.cooldown_seconds * 2)
        self._last_alert = {
            k: v for k, v in self._last_alert.items() if v > cutoff
        }


class AlertingConsumer:
    """
    Kafka consumer that processes anomalies and sends alerts.

    Pipeline: anomalies topic -> evaluate -> send alerts
    """

    def __init__(self):
        self.consumer = KafkaConsumerClient(
            topics=[settings.kafka_anomalies_topic],
            group_id=f"{settings.kafka_consumer_group}-alerting",
        )

        self._throttler = AlertThrottler(cooldown_seconds=300)
        self._running = False
        self._http_client: Optional[httpx.AsyncClient] = None

        self._stats = {
            "processed": 0,
            "alerts_sent": 0,
            "alerts_throttled": 0,
            "errors": 0,
        }

    async def start(self) -> None:
        """Start the consumer."""
        logger.info("Starting alerting consumer...")

        self._http_client = httpx.AsyncClient(timeout=30.0)
        await self.consumer.start()

        self._running = True
        logger.info(f"Alerting consumer started. Consuming from: {settings.kafka_anomalies_topic}")

        try:
            await self.consumer.process_messages(
                handler=self._process_anomaly,
                max_concurrent=10,
            )
        except asyncio.CancelledError:
            logger.info("Consumer cancelled")
        finally:
            await self.stop()

    async def stop(self) -> None:
        """Stop the consumer."""
        self._running = False
        await self.consumer.stop()
        if self._http_client:
            await self._http_client.aclose()
        logger.info(f"Alerting consumer stopped. Stats: {self._stats}")

    async def _process_anomaly(self, message: Dict[str, Any]) -> None:
        """Process an anomaly and send alert if needed."""
        try:
            anomaly = message.get("value", {})
            self._stats["processed"] += 1

            # Determine severity
            severity = self._determine_severity(anomaly)

            # Create alert key for throttling
            alert_key = self._create_alert_key(anomaly)

            # Check throttling
            if not self._throttler.should_alert(alert_key):
                self._stats["alerts_throttled"] += 1
                logger.debug(f"Alert throttled: {alert_key}")
                return

            # Build alert
            alert = self._build_alert(anomaly, severity)

            # Send alerts through configured channels
            await self._send_alerts(alert)

            self._stats["alerts_sent"] += 1

        except Exception as e:
            self._stats["errors"] += 1
            logger.error(f"Error processing anomaly: {e}", exc_info=True)

    def _determine_severity(self, anomaly: Dict[str, Any]) -> str:
        """Determine alert severity based on anomaly score."""
        score = anomaly.get("anomaly_score", 0)
        level = anomaly.get("level", "").upper()

        # Critical if high score + error/critical log level
        if score >= settings.alert_severity_critical_threshold:
            return "critical"
        if score >= settings.alert_severity_high_threshold or level in ("CRITICAL", "FATAL"):
            return "high"
        if score >= settings.alert_severity_medium_threshold or level == "ERROR":
            return "medium"
        return "low"

    def _create_alert_key(self, anomaly: Dict[str, Any]) -> str:
        """Create a unique key for throttling similar alerts."""
        source = anomaly.get("source", "unknown")
        service = anomaly.get("service", "unknown")
        pattern_id = anomaly.get("pattern_id", "unknown")
        return f"{source}:{service}:{pattern_id}"

    def _build_alert(self, anomaly: Dict[str, Any], severity: str) -> Dict[str, Any]:
        """Build an alert object from an anomaly."""
        return {
            "id": str(uuid4()),
            "timestamp": datetime.utcnow().isoformat(),
            "severity": severity,
            "title": self._generate_title(anomaly, severity),
            "description": self._generate_description(anomaly),
            "source": anomaly.get("source"),
            "service": anomaly.get("service"),
            "hostname": anomaly.get("hostname"),
            "anomaly_score": anomaly.get("anomaly_score"),
            "log_level": anomaly.get("level"),
            "log_message": anomaly.get("message", "")[:500],
            "pattern_id": anomaly.get("pattern_id"),
            "is_rare_pattern": anomaly.get("is_rare_pattern", False),
            "log_timestamp": anomaly.get("log_timestamp"),
        }

    def _generate_title(self, anomaly: Dict[str, Any], severity: str) -> str:
        """Generate alert title."""
        source = anomaly.get("source", "Unknown")
        service = anomaly.get("service", "Unknown")
        score = anomaly.get("anomaly_score", 0)

        severity_emoji = {
            "critical": "🔴",
            "high": "🟠",
            "medium": "🟡",
            "low": "🟢",
        }

        return (
            f"{severity_emoji.get(severity, '⚪')} [{severity.upper()}] "
            f"Anomaly detected in {service} ({source}) - Score: {score:.2f}"
        )

    def _generate_description(self, anomaly: Dict[str, Any]) -> str:
        """Generate alert description."""
        parts = []

        message = anomaly.get("message", "")
        if message:
            parts.append(f"**Log Message:** {message[:300]}")

        hostname = anomaly.get("hostname")
        if hostname:
            parts.append(f"**Host:** {hostname}")

        pattern = anomaly.get("pattern_id")
        if pattern:
            is_rare = anomaly.get("is_rare_pattern", False)
            rare_note = " (rare pattern)" if is_rare else ""
            parts.append(f"**Pattern:** {pattern}{rare_note}")

        model_scores = anomaly.get("model_scores", {})
        if model_scores:
            scores_str = ", ".join(f"{k}: {v:.2f}" for k, v in model_scores.items())
            parts.append(f"**Model Scores:** {scores_str}")

        return "\n".join(parts)

    async def _send_alerts(self, alert: Dict[str, Any]) -> None:
        """Send alert through all configured channels."""
        tasks = []

        # Slack
        if settings.slack_webhook_url:
            tasks.append(self._send_slack_alert(alert))

        # Email
        if settings.smtp_host and settings.alert_email_to:
            tasks.append(self._send_email_alert(alert))

        # Webhook
        if settings.alert_webhook_url:
            tasks.append(self._send_webhook_alert(alert))

        if tasks:
            await asyncio.gather(*tasks, return_exceptions=True)
        else:
            logger.warning("No alert channels configured")

    async def _send_slack_alert(self, alert: Dict[str, Any]) -> None:
        """Send alert to Slack."""
        if not settings.slack_webhook_url:
            return

        severity_colors = {
            "critical": "#FF0000",
            "high": "#FFA500",
            "medium": "#FFFF00",
            "low": "#00FF00",
        }

        payload = {
            "channel": settings.slack_channel,
            "attachments": [
                {
                    "color": severity_colors.get(alert["severity"], "#808080"),
                    "title": alert["title"],
                    "text": alert["description"],
                    "fields": [
                        {"title": "Source", "value": alert.get("source", "N/A"), "short": True},
                        {"title": "Service", "value": alert.get("service", "N/A"), "short": True},
                        {"title": "Score", "value": f"{alert.get('anomaly_score', 0):.2f}", "short": True},
                        {"title": "Severity", "value": alert["severity"].upper(), "short": True},
                    ],
                    "footer": "AI Log Analyzer",
                    "ts": int(datetime.utcnow().timestamp()),
                }
            ],
        }

        try:
            response = await self._http_client.post(
                settings.slack_webhook_url,
                json=payload,
            )
            response.raise_for_status()
            logger.info(f"Slack alert sent: {alert['id']}")
        except Exception as e:
            logger.error(f"Failed to send Slack alert: {e}")

    async def _send_email_alert(self, alert: Dict[str, Any]) -> None:
        """Send alert via email."""
        # Email sending implementation would go here
        # Using aiosmtplib for async email
        logger.info(f"Email alert would be sent: {alert['id']}")

    async def _send_webhook_alert(self, alert: Dict[str, Any]) -> None:
        """Send alert to custom webhook."""
        if not settings.alert_webhook_url:
            return

        try:
            response = await self._http_client.post(
                settings.alert_webhook_url,
                json=alert,
                headers={"Content-Type": "application/json"},
            )
            response.raise_for_status()
            logger.info(f"Webhook alert sent: {alert['id']}")
        except Exception as e:
            logger.error(f"Failed to send webhook alert: {e}")


async def main():
    """Main entry point."""
    consumer = AlertingConsumer()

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

