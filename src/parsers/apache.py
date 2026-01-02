"""
Apache and Nginx log parsers.
Handles common web server access and error log formats.
"""

import re
from datetime import datetime
from typing import Optional

from src.parsers.base import BaseParser, ParsedLog, register_parser


@register_parser
class ApacheAccessParser(BaseParser):
    """
    Parser for Apache/Nginx combined access log format.

    Example:
    127.0.0.1 - frank [10/Oct/2023:13:55:36 -0700] "GET /apache_pb.gif HTTP/1.0" 200 2326
    """

    name = "apache-access"
    priority = 85

    # Combined log format pattern
    COMBINED_PATTERN = re.compile(
        r'^(\S+)\s+'  # IP address
        r'(\S+)\s+'  # Identity (usually -)
        r'(\S+)\s+'  # User
        r'\[([^\]]+)\]\s+'  # Timestamp
        r'"([^"]*)"'  # Request line
        r'(?:\s+(\d{3}))?'  # Status code
        r'(?:\s+(\S+))?'  # Bytes
        r'(?:\s+"([^"]*)")?'  # Referer
        r'(?:\s+"([^"]*)")?'  # User agent
    )

    # Common log format pattern (no referer/user-agent)
    COMMON_PATTERN = re.compile(
        r'^(\S+)\s+'  # IP address
        r'(\S+)\s+'  # Identity
        r'(\S+)\s+'  # User
        r'\[([^\]]+)\]\s+'  # Timestamp
        r'"([^"]*)"'  # Request line
        r'(?:\s+(\d{3}))?'  # Status code
        r'(?:\s+(\S+))?'  # Bytes
    )

    def can_parse(self, log_line: str) -> bool:
        """Check if log line matches Apache access log format."""
        return bool(self.COMBINED_PATTERN.match(log_line) or self.COMMON_PATTERN.match(log_line))

    def parse(self, log_line: str, source: str = "unknown") -> ParsedLog:
        """Parse Apache access log line."""
        match = self.COMBINED_PATTERN.match(log_line)
        is_combined = True
        if not match:
            match = self.COMMON_PATTERN.match(log_line)
            is_combined = False

        if not match:
            return ParsedLog(
                timestamp=datetime.utcnow(),
                message=log_line,
                raw_log=log_line,
                source=source,
                parse_success=False,
                parser_used=self.name,
            )

        ip_address = match.group(1)
        identity = match.group(2)
        user = match.group(3)
        timestamp_str = match.group(4)
        request_line = match.group(5)
        status_code = match.group(6) if len(match.groups()) > 5 else None
        bytes_sent = match.group(7) if len(match.groups()) > 6 else None

        referer = match.group(8) if is_combined and len(match.groups()) > 7 else None
        user_agent = match.group(9) if is_combined and len(match.groups()) > 8 else None

        # Parse request line
        request_parts = request_line.split() if request_line else []
        method = request_parts[0] if len(request_parts) > 0 else None
        path = request_parts[1] if len(request_parts) > 1 else None
        protocol = request_parts[2] if len(request_parts) > 2 else None

        # Parse timestamp
        timestamp = self._parse_timestamp(timestamp_str)

        # Determine log level based on status code
        level = self._status_to_level(int(status_code)) if status_code else "INFO"

        # Build message
        message = f"{method} {path} - {status_code}" if method and path else request_line

        parsed_fields = {
            "ip_address": ip_address,
            "user": user if user != "-" else None,
            "method": method,
            "path": path,
            "protocol": protocol,
            "status_code": int(status_code) if status_code and status_code.isdigit() else None,
            "bytes_sent": int(bytes_sent) if bytes_sent and bytes_sent.isdigit() else None,
            "referer": referer if referer and referer != "-" else None,
            "user_agent": user_agent if user_agent else None,
            "request_line": request_line,
        }

        return ParsedLog(
            timestamp=timestamp or datetime.utcnow(),
            level=level,
            message=message,
            source=source,
            raw_log=log_line,
            parser_used=self.name,
            parsed_fields={k: v for k, v in parsed_fields.items() if v is not None},
        )

    def _parse_timestamp(self, ts_str: str) -> Optional[datetime]:
        """Parse Apache timestamp format."""
        # Format: 10/Oct/2023:13:55:36 -0700
        try:
            # Remove timezone for simpler parsing
            ts_clean = ts_str.split()[0] if " " in ts_str else ts_str
            return datetime.strptime(ts_clean, "%d/%b/%Y:%H:%M:%S")
        except ValueError:
            return None

    def _status_to_level(self, status: int) -> str:
        """Convert HTTP status code to log level."""
        if status >= 500:
            return "ERROR"
        elif status >= 400:
            return "WARNING"
        elif status >= 300:
            return "INFO"
        else:
            return "INFO"


@register_parser
class ApacheErrorParser(BaseParser):
    """
    Parser for Apache/Nginx error log format.

    Example:
    [Wed Oct 11 14:32:52.123456 2023] [error] [pid 1234] [client 127.0.0.1:12345] Error message
    """

    name = "apache-error"
    priority = 84

    # Apache 2.4+ error log pattern
    ERROR_PATTERN = re.compile(
        r'^\[([^\]]+)\]\s+'  # Timestamp
        r'\[([^\]]+)\]\s+'  # Module/Level
        r'(?:\[pid\s+(\d+)(?::tid\s+\d+)?\]\s+)?'  # PID (optional)
        r'(?:\[client\s+([^\]]+)\]\s+)?'  # Client (optional)
        r'(.*)$'  # Message
    )

    # Nginx error log pattern
    NGINX_ERROR_PATTERN = re.compile(
        r'^(\d{4}/\d{2}/\d{2}\s+\d{2}:\d{2}:\d{2})\s+'  # Timestamp
        r'\[([^\]]+)\]\s+'  # Level
        r'(\d+)#(\d+):\s*'  # PID#TID
        r'(?:\*(\d+)\s+)?'  # Connection ID (optional)
        r'(.*)$'  # Message
    )

    def can_parse(self, log_line: str) -> bool:
        """Check if log line matches Apache/Nginx error log format."""
        return bool(
            self.ERROR_PATTERN.match(log_line) or
            self.NGINX_ERROR_PATTERN.match(log_line)
        )

    def parse(self, log_line: str, source: str = "unknown") -> ParsedLog:
        """Parse Apache/Nginx error log line."""
        # Try Apache format first
        match = self.ERROR_PATTERN.match(log_line)
        if match:
            return self._parse_apache_error(match, log_line, source)

        # Try Nginx format
        match = self.NGINX_ERROR_PATTERN.match(log_line)
        if match:
            return self._parse_nginx_error(match, log_line, source)

        return ParsedLog(
            timestamp=datetime.utcnow(),
            message=log_line,
            raw_log=log_line,
            source=source,
            parse_success=False,
            parser_used=self.name,
        )

    def _parse_apache_error(self, match, log_line: str, source: str) -> ParsedLog:
        """Parse Apache error log format."""
        timestamp_str = match.group(1)
        level_module = match.group(2)
        pid = match.group(3)
        client = match.group(4)
        message = match.group(5)

        # Extract level from module:level format
        level = "ERROR"
        if ":" in level_module:
            parts = level_module.split(":")
            level = parts[-1].strip()
        else:
            level = level_module

        timestamp = self._parse_apache_timestamp(timestamp_str)

        parsed_fields = {
            "module": level_module,
            "pid": int(pid) if pid else None,
            "client": client,
        }

        return ParsedLog(
            timestamp=timestamp or datetime.utcnow(),
            level=self.normalize_level(level),
            message=message,
            source=source,
            raw_log=log_line,
            parser_used=f"{self.name}-apache",
            parsed_fields={k: v for k, v in parsed_fields.items() if v is not None},
        )

    def _parse_nginx_error(self, match, log_line: str, source: str) -> ParsedLog:
        """Parse Nginx error log format."""
        timestamp_str = match.group(1)
        level = match.group(2)
        pid = match.group(3)
        tid = match.group(4)
        connection_id = match.group(5)
        message = match.group(6)

        timestamp = self._parse_nginx_timestamp(timestamp_str)

        parsed_fields = {
            "pid": int(pid),
            "tid": int(tid),
            "connection_id": int(connection_id) if connection_id else None,
        }

        return ParsedLog(
            timestamp=timestamp or datetime.utcnow(),
            level=self.normalize_level(level),
            message=message,
            source=source,
            raw_log=log_line,
            parser_used=f"{self.name}-nginx",
            parsed_fields={k: v for k, v in parsed_fields.items() if v is not None},
        )

    def _parse_apache_timestamp(self, ts_str: str) -> Optional[datetime]:
        """Parse Apache error log timestamp."""
        formats = [
            "%a %b %d %H:%M:%S.%f %Y",
            "%a %b %d %H:%M:%S %Y",
        ]
        for fmt in formats:
            try:
                return datetime.strptime(ts_str, fmt)
            except ValueError:
                continue
        return None

    def _parse_nginx_timestamp(self, ts_str: str) -> Optional[datetime]:
        """Parse Nginx error log timestamp."""
        try:
            return datetime.strptime(ts_str, "%Y/%m/%d %H:%M:%S")
        except ValueError:
            return None

