"""
Syslog parser.
Handles RFC 3164 and RFC 5424 syslog formats.
"""

import re
from datetime import datetime
from typing import Dict, Optional, Tuple

from src.parsers.base import BaseParser, ParsedLog, register_parser


@register_parser
class SyslogParser(BaseParser):
    """
    Parser for Syslog format logs.

    Supports:
    - RFC 3164 (BSD Syslog)
    - RFC 5424 (Modern Syslog)
    """

    name = "syslog"
    priority = 80

    # RFC 3164 pattern
    # Example: <34>Oct 11 22:14:15 mymachine su: 'su root' failed for lonvick
    RFC3164_PATTERN = re.compile(
        r"^(?:<(\d{1,3})>)?"  # Priority (optional)
        r"(\w{3}\s+\d{1,2}\s+\d{2}:\d{2}:\d{2})\s+"  # Timestamp
        r"(\S+)\s+"  # Hostname
        r"(\S+?)(?:\[(\d+)\])?:\s*"  # Process name and optional PID
        r"(.*)$"  # Message
    )

    # RFC 5424 pattern
    # Example: <34>1 2023-10-11T22:14:15.003Z mymachine su - ID47 - 'su root' failed
    RFC5424_PATTERN = re.compile(
        r"^<(\d{1,3})>(\d+)\s+"  # Priority and version
        r"(\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(?:\.\d+)?(?:Z|[+-]\d{2}:?\d{2})?)\s+"  # Timestamp
        r"(\S+)\s+"  # Hostname
        r"(\S+)\s+"  # App name
        r"(\S+)\s+"  # Process ID
        r"(\S+)\s+"  # Message ID
        r"(?:\[([^\]]+)\])?\s*"  # Structured data (optional)
        r"(.*)$"  # Message
    )

    # Facility names
    FACILITIES = [
        "kern", "user", "mail", "daemon", "auth", "syslog", "lpr", "news",
        "uucp", "cron", "authpriv", "ftp", "ntp", "audit", "alert", "clock",
        "local0", "local1", "local2", "local3", "local4", "local5", "local6", "local7",
    ]

    # Severity levels
    SEVERITIES = [
        "emergency", "alert", "critical", "error", "warning", "notice", "info", "debug"
    ]

    def can_parse(self, log_line: str) -> bool:
        """Check if log line matches syslog format."""
        log_line = log_line.strip()

        # Check for priority tag
        if log_line.startswith("<"):
            return True

        # Check for RFC 3164 timestamp pattern
        if re.match(r"^\w{3}\s+\d{1,2}\s+\d{2}:\d{2}:\d{2}", log_line):
            return True

        return False

    def parse(self, log_line: str, source: str = "unknown") -> ParsedLog:
        """Parse syslog format log line."""
        log_line = log_line.strip()

        # Try RFC 5424 first (more specific)
        result = self._parse_rfc5424(log_line, source)
        if result:
            return result

        # Fall back to RFC 3164
        result = self._parse_rfc3164(log_line, source)
        if result:
            return result

        # Fallback for non-standard syslog
        return self._parse_fallback(log_line, source)

    def _parse_rfc5424(self, log_line: str, source: str) -> Optional[ParsedLog]:
        """Parse RFC 5424 format."""
        match = self.RFC5424_PATTERN.match(log_line)
        if not match:
            return None

        priority = int(match.group(1))
        facility, severity = self._decode_priority(priority)

        timestamp = self._parse_timestamp(match.group(3))
        hostname = match.group(4) if match.group(4) != "-" else None
        app_name = match.group(5) if match.group(5) != "-" else None
        proc_id = match.group(6) if match.group(6) != "-" else None
        msg_id = match.group(7) if match.group(7) != "-" else None
        structured_data = match.group(8)
        message = match.group(9)

        parsed_fields = {
            "facility": facility,
            "facility_name": self.FACILITIES[facility] if facility < len(self.FACILITIES) else str(facility),
            "severity": severity,
            "syslog_version": int(match.group(2)),
            "proc_id": proc_id,
            "msg_id": msg_id,
        }

        if structured_data:
            parsed_fields["structured_data"] = structured_data

        return ParsedLog(
            timestamp=timestamp or datetime.utcnow(),
            level=self.normalize_level(self.SEVERITIES[severity] if severity < len(self.SEVERITIES) else "unknown"),
            message=message,
            source=source,
            hostname=hostname,
            service=app_name,
            raw_log=log_line,
            parser_used=f"{self.name}-rfc5424",
            parsed_fields=parsed_fields,
        )

    def _parse_rfc3164(self, log_line: str, source: str) -> Optional[ParsedLog]:
        """Parse RFC 3164 format."""
        match = self.RFC3164_PATTERN.match(log_line)
        if not match:
            return None

        priority = int(match.group(1)) if match.group(1) else 13  # Default: user.notice
        facility, severity = self._decode_priority(priority)

        timestamp = self._parse_bsd_timestamp(match.group(2))
        hostname = match.group(3)
        process_name = match.group(4)
        pid = match.group(5)
        message = match.group(6)

        parsed_fields = {
            "facility": facility,
            "facility_name": self.FACILITIES[facility] if facility < len(self.FACILITIES) else str(facility),
            "severity": severity,
            "process_name": process_name,
        }

        if pid:
            parsed_fields["pid"] = int(pid)

        return ParsedLog(
            timestamp=timestamp or datetime.utcnow(),
            level=self.normalize_level(self.SEVERITIES[severity] if severity < len(self.SEVERITIES) else "unknown"),
            message=message,
            source=source,
            hostname=hostname,
            service=process_name,
            raw_log=log_line,
            parser_used=f"{self.name}-rfc3164",
            parsed_fields=parsed_fields,
        )

    def _parse_fallback(self, log_line: str, source: str) -> ParsedLog:
        """Fallback parser for non-standard syslog."""
        # Try to extract priority
        priority_match = re.match(r"^<(\d{1,3})>(.*)$", log_line)
        if priority_match:
            priority = int(priority_match.group(1))
            facility, severity = self._decode_priority(priority)
            message = priority_match.group(2)
        else:
            facility, severity = 1, 6  # user.info
            message = log_line

        return ParsedLog(
            timestamp=datetime.utcnow(),
            level=self.normalize_level(self.SEVERITIES[severity] if severity < len(self.SEVERITIES) else "info"),
            message=message.strip(),
            source=source,
            raw_log=log_line,
            parser_used=f"{self.name}-fallback",
            parsed_fields={
                "facility": facility,
                "severity": severity,
            },
        )

    def _decode_priority(self, priority: int) -> Tuple[int, int]:
        """Decode syslog priority into facility and severity."""
        facility = priority >> 3
        severity = priority & 0x07
        return facility, severity

    def _parse_timestamp(self, ts_str: str) -> Optional[datetime]:
        """Parse ISO 8601 timestamp."""
        formats = [
            "%Y-%m-%dT%H:%M:%S.%fZ",
            "%Y-%m-%dT%H:%M:%SZ",
            "%Y-%m-%dT%H:%M:%S.%f",
            "%Y-%m-%dT%H:%M:%S",
        ]

        for fmt in formats:
            try:
                return datetime.strptime(ts_str.replace("Z", ""), fmt.replace("Z", ""))
            except ValueError:
                continue
        return None

    def _parse_bsd_timestamp(self, ts_str: str) -> Optional[datetime]:
        """Parse BSD syslog timestamp (no year)."""
        try:
            dt = datetime.strptime(ts_str, "%b %d %H:%M:%S")
            return dt.replace(year=datetime.now().year)
        except ValueError:
            try:
                dt = datetime.strptime(ts_str, "%b  %d %H:%M:%S")
                return dt.replace(year=datetime.now().year)
            except ValueError:
                return None

