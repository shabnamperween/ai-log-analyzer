"""
Generic fallback log parser.
Attempts to extract common patterns from any log format.
"""

import re
from datetime import datetime
from typing import Optional

from src.parsers.base import BaseParser, ParsedLog, register_parser


class GenericParser(BaseParser):
    """
    Fallback parser that attempts to extract common patterns.

    Uses heuristics to find timestamps, log levels, and messages
    from unstructured log lines.
    """

    name = "generic"
    priority = -1  # Lowest priority - fallback

    # Common timestamp patterns
    TIMESTAMP_PATTERNS = [
        # ISO 8601
        (
            r"(\d{4}-\d{2}-\d{2}[T ]\d{2}:\d{2}:\d{2}(?:\.\d+)?(?:Z|[+-]\d{2}:?\d{2})?)",
            [
                "%Y-%m-%dT%H:%M:%S.%fZ",
                "%Y-%m-%dT%H:%M:%SZ",
                "%Y-%m-%dT%H:%M:%S.%f",
                "%Y-%m-%dT%H:%M:%S",
                "%Y-%m-%d %H:%M:%S.%f",
                "%Y-%m-%d %H:%M:%S",
            ],
        ),
        # Common date formats
        (
            r"(\d{2}/\w{3}/\d{4}:\d{2}:\d{2}:\d{2})",
            ["%d/%b/%Y:%H:%M:%S"],
        ),
        # Syslog timestamp
        (
            r"(\w{3}\s+\d{1,2}\s+\d{2}:\d{2}:\d{2})",
            ["%b %d %H:%M:%S", "%b  %d %H:%M:%S"],
        ),
        # Unix timestamp
        (r"(\d{10}(?:\.\d+)?)", ["unix"]),
    ]

    # Log level patterns
    LEVEL_PATTERN = re.compile(
        r"\b(DEBUG|INFO|INFORMATION|NOTICE|WARN|WARNING|ERROR|ERR|CRITICAL|CRIT|FATAL|EMERGENCY|EMERG|ALERT|TRACE)\b",
        re.IGNORECASE,
    )

    def can_parse(self, log_line: str) -> bool:
        """Generic parser can always parse (fallback)."""
        return True

    def parse(self, log_line: str, source: str = "unknown") -> ParsedLog:
        """Parse log line using heuristics."""
        timestamp = self._extract_timestamp(log_line)
        level = self._extract_level(log_line)
        message = self._extract_message(log_line, timestamp, level)

        return ParsedLog(
            timestamp=timestamp or datetime.utcnow(),
            level=self.normalize_level(level) if level else "UNKNOWN",
            message=message,
            source=source,
            raw_log=log_line,
            parser_used=self.name,
            parsed_fields={
                "extracted_timestamp": timestamp is not None,
                "extracted_level": level is not None,
            },
        )

    def _extract_timestamp(self, log_line: str) -> Optional[datetime]:
        """Attempt to extract timestamp from log line."""
        for pattern, formats in self.TIMESTAMP_PATTERNS:
            match = re.search(pattern, log_line)
            if match:
                ts_str = match.group(1)

                # Handle Unix timestamp
                if formats == ["unix"]:
                    try:
                        ts_float = float(ts_str)
                        return datetime.fromtimestamp(ts_float)
                    except (ValueError, OSError):
                        continue

                # Try each format
                for fmt in formats:
                    try:
                        dt = datetime.strptime(ts_str.strip(), fmt)
                        # Handle year for syslog format
                        if dt.year == 1900:
                            dt = dt.replace(year=datetime.now().year)
                        return dt
                    except ValueError:
                        continue

        return None

    def _extract_level(self, log_line: str) -> Optional[str]:
        """Extract log level from log line."""
        match = self.LEVEL_PATTERN.search(log_line)
        return match.group(1) if match else None

    def _extract_message(
        self,
        log_line: str,
        timestamp: Optional[datetime],
        level: Optional[str],
    ) -> str:
        """Extract the main message portion of the log."""
        message = log_line

        # Remove timestamp patterns
        for pattern, _ in self.TIMESTAMP_PATTERNS:
            message = re.sub(pattern, "", message)

        # Remove level if found
        if level:
            message = re.sub(rf"\b{level}\b", "", message, flags=re.IGNORECASE)

        # Clean up whitespace and common separators
        message = re.sub(r"^\s*[-:\[\]|]+\s*", "", message)
        message = re.sub(r"\s+", " ", message).strip()

        return message if message else log_line


# Register the generic parser
register_parser(GenericParser)

