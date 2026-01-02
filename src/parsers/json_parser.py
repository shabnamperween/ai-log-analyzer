"""
JSON log parser.
Handles structured JSON log formats with various field mappings.
"""

import json
import re
from datetime import datetime
from typing import Any, Dict, List, Optional

from src.parsers.base import BaseParser, ParsedLog, register_parser


@register_parser
class JSONParser(BaseParser):
    """
    Parser for JSON-formatted logs.

    Supports various JSON log formats including:
    - Standard JSON logs
    - ECS (Elastic Common Schema)
    - Bunyan
    - Pino
    - Winston
    - Custom formats
    """

    name = "json"
    priority = 90  # High priority for JSON logs

    # Field mappings for different JSON log formats
    TIMESTAMP_FIELDS = [
        "@timestamp",
        "timestamp",
        "time",
        "ts",
        "datetime",
        "date",
        "created_at",
        "logged_at",
    ]

    LEVEL_FIELDS = [
        "level",
        "severity",
        "log.level",
        "loglevel",
        "lvl",
        "priority",
    ]

    MESSAGE_FIELDS = [
        "message",
        "msg",
        "text",
        "log",
        "body",
        "content",
    ]

    HOSTNAME_FIELDS = [
        "hostname",
        "host",
        "host.name",
        "server",
        "node",
        "instance",
    ]

    SERVICE_FIELDS = [
        "service",
        "service.name",
        "application",
        "app",
        "name",
        "component",
    ]

    # Pattern to detect JSON
    JSON_PATTERN = re.compile(r"^\s*\{.*\}\s*$", re.DOTALL)

    def can_parse(self, log_line: str) -> bool:
        """Check if the log line is valid JSON."""
        log_line = log_line.strip()
        if not log_line.startswith("{"):
            return False

        try:
            json.loads(log_line)
            return True
        except json.JSONDecodeError:
            return False

    def parse(self, log_line: str, source: str = "unknown") -> ParsedLog:
        """Parse JSON log line."""
        try:
            data = json.loads(log_line.strip())
        except json.JSONDecodeError as e:
            return ParsedLog(
                timestamp=datetime.utcnow(),
                message=log_line,
                raw_log=log_line,
                source=source,
                parse_success=False,
                parser_used=self.name,
                parsed_fields={"error": str(e)},
            )

        timestamp = self._extract_timestamp(data)
        level = self._extract_field(data, self.LEVEL_FIELDS)
        message = self._extract_field(data, self.MESSAGE_FIELDS) or str(data)
        hostname = self._extract_field(data, self.HOSTNAME_FIELDS)
        service = self._extract_field(data, self.SERVICE_FIELDS)

        # Normalize level if numeric (e.g., Bunyan/Pino)
        if level and str(level).isdigit():
            level = self._numeric_to_level(int(level))

        return ParsedLog(
            timestamp=timestamp or datetime.utcnow(),
            level=self.normalize_level(str(level)) if level else "UNKNOWN",
            message=str(message),
            source=source,
            hostname=hostname,
            service=service,
            raw_log=log_line,
            parser_used=self.name,
            parsed_fields=self._flatten_dict(data),
        )

    def _extract_field(
        self, data: Dict[str, Any], field_names: List[str]
    ) -> Optional[Any]:
        """Extract a field from the data using multiple possible field names."""
        for field in field_names:
            if "." in field:
                # Handle nested fields
                value = self._get_nested(data, field)
                if value is not None:
                    return value
            elif field in data:
                return data[field]
        return None

    def _get_nested(self, data: Dict[str, Any], path: str) -> Optional[Any]:
        """Get a nested field value using dot notation."""
        keys = path.split(".")
        value = data
        for key in keys:
            if isinstance(value, dict) and key in value:
                value = value[key]
            else:
                return None
        return value

    def _extract_timestamp(self, data: Dict[str, Any]) -> Optional[datetime]:
        """Extract and parse timestamp from JSON data."""
        for field in self.TIMESTAMP_FIELDS:
            ts_value = self._extract_field(data, [field])
            if ts_value is None:
                continue

            # Handle numeric timestamps
            if isinstance(ts_value, (int, float)):
                try:
                    # Determine if milliseconds or seconds
                    if ts_value > 1e12:
                        return datetime.fromtimestamp(ts_value / 1000)
                    return datetime.fromtimestamp(ts_value)
                except (ValueError, OSError):
                    continue

            # Handle string timestamps
            if isinstance(ts_value, str):
                parsed = self._parse_timestamp_string(ts_value)
                if parsed:
                    return parsed

        return None

    def _parse_timestamp_string(self, ts_str: str) -> Optional[datetime]:
        """Parse a timestamp string in various formats."""
        formats = [
            "%Y-%m-%dT%H:%M:%S.%fZ",
            "%Y-%m-%dT%H:%M:%SZ",
            "%Y-%m-%dT%H:%M:%S.%f%z",
            "%Y-%m-%dT%H:%M:%S%z",
            "%Y-%m-%dT%H:%M:%S.%f",
            "%Y-%m-%dT%H:%M:%S",
            "%Y-%m-%d %H:%M:%S.%f",
            "%Y-%m-%d %H:%M:%S",
        ]

        # Remove timezone suffix for simpler parsing
        ts_clean = ts_str.replace("Z", "+00:00")

        for fmt in formats:
            try:
                return datetime.strptime(ts_str, fmt)
            except ValueError:
                try:
                    return datetime.strptime(ts_clean, fmt)
                except ValueError:
                    continue

        return None

    def _numeric_to_level(self, level: int) -> str:
        """Convert numeric log level (Bunyan/Pino style) to string."""
        level_map = {
            10: "trace",
            20: "debug",
            30: "info",
            40: "warn",
            50: "error",
            60: "fatal",
        }
        return level_map.get(level, str(level))

    def _flatten_dict(
        self, data: Dict[str, Any], prefix: str = ""
    ) -> Dict[str, Any]:
        """Flatten nested dictionary for storage."""
        result = {}
        for key, value in data.items():
            new_key = f"{prefix}.{key}" if prefix else key
            if isinstance(value, dict):
                result.update(self._flatten_dict(value, new_key))
            elif isinstance(value, list):
                result[new_key] = value
            else:
                result[new_key] = value
        return result

