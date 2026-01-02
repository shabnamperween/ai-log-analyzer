"""
Base log parser and parser registry.
Provides abstract base class and automatic format detection.
"""

import logging
import re
from abc import ABC, abstractmethod
from datetime import datetime
from typing import Any, Dict, List, Optional, Type

from pydantic import BaseModel, Field

logger = logging.getLogger(__name__)


class ParsedLog(BaseModel):
    """Standardized parsed log structure."""

    timestamp: datetime
    level: str = "UNKNOWN"
    message: str
    source: str = "unknown"
    hostname: Optional[str] = None
    service: Optional[str] = None
    raw_log: str
    parsed_fields: Dict[str, Any] = Field(default_factory=dict)
    parse_success: bool = True
    parser_used: str = "unknown"


class BaseParser(ABC):
    """Abstract base class for log parsers."""

    name: str = "base"
    priority: int = 0  # Higher priority parsers are tried first

    @abstractmethod
    def can_parse(self, log_line: str) -> bool:
        """
        Check if this parser can handle the given log line.

        Args:
            log_line: Raw log line to check

        Returns:
            True if this parser can handle the log
        """
        pass

    @abstractmethod
    def parse(self, log_line: str, source: str = "unknown") -> ParsedLog:
        """
        Parse a log line into structured format.

        Args:
            log_line: Raw log line to parse
            source: Source identifier for the log

        Returns:
            ParsedLog object with extracted fields
        """
        pass

    def parse_batch(
        self, log_lines: List[str], source: str = "unknown"
    ) -> List[ParsedLog]:
        """Parse multiple log lines."""
        return [self.parse(line, source) for line in log_lines if line.strip()]

    @staticmethod
    def normalize_level(level: str) -> str:
        """Normalize log level to standard format."""
        level_map = {
            # Standard levels
            "debug": "DEBUG",
            "info": "INFO",
            "information": "INFO",
            "warn": "WARNING",
            "warning": "WARNING",
            "error": "ERROR",
            "err": "ERROR",
            "critical": "CRITICAL",
            "crit": "CRITICAL",
            "fatal": "CRITICAL",
            "emergency": "CRITICAL",
            "emerg": "CRITICAL",
            "alert": "CRITICAL",
            "notice": "INFO",
            "trace": "DEBUG",
            # Syslog numeric priorities
            "0": "CRITICAL",
            "1": "CRITICAL",
            "2": "CRITICAL",
            "3": "ERROR",
            "4": "WARNING",
            "5": "INFO",
            "6": "INFO",
            "7": "DEBUG",
        }
        return level_map.get(level.lower().strip(), "UNKNOWN")


class ParserRegistry:
    """
    Registry for log parsers with automatic format detection.

    Maintains a list of parsers sorted by priority and provides
    automatic parser selection based on log content.
    """

    def __init__(self):
        self._parsers: List[BaseParser] = []
        self._parser_cache: Dict[str, BaseParser] = {}

    def register(self, parser: BaseParser) -> None:
        """Register a parser."""
        self._parsers.append(parser)
        self._parsers.sort(key=lambda p: p.priority, reverse=True)
        logger.debug(f"Registered parser: {parser.name}")

    def register_class(self, parser_class: Type[BaseParser]) -> None:
        """Register a parser class (instantiates it)."""
        self.register(parser_class())

    def get_parser(self, log_line: str) -> BaseParser:
        """
        Find the appropriate parser for a log line.

        Uses caching based on log line prefix for performance.

        Args:
            log_line: Log line to find parser for

        Returns:
            Parser instance that can handle the log
        """
        # Create a cache key from the first 100 chars
        cache_key = log_line[:100] if len(log_line) > 100 else log_line

        if cache_key in self._parser_cache:
            return self._parser_cache[cache_key]

        for parser in self._parsers:
            try:
                if parser.can_parse(log_line):
                    self._parser_cache[cache_key] = parser
                    return parser
            except Exception as e:
                logger.warning(f"Parser {parser.name} error during can_parse: {e}")
                continue

        # Return fallback parser
        from src.parsers.generic import GenericParser

        fallback = GenericParser()
        return fallback

    def parse(self, log_line: str, source: str = "unknown") -> ParsedLog:
        """
        Parse a log line using the appropriate parser.

        Args:
            log_line: Raw log line to parse
            source: Source identifier

        Returns:
            ParsedLog with extracted fields
        """
        parser = self.get_parser(log_line)
        try:
            return parser.parse(log_line, source)
        except Exception as e:
            logger.error(f"Parser {parser.name} failed: {e}")
            # Return a minimal parsed log on failure
            return ParsedLog(
                timestamp=datetime.utcnow(),
                message=log_line,
                raw_log=log_line,
                source=source,
                parse_success=False,
                parser_used=parser.name,
            )

    def parse_batch(
        self, log_lines: List[str], source: str = "unknown"
    ) -> List[ParsedLog]:
        """Parse multiple log lines."""
        return [
            self.parse(line, source) for line in log_lines if line and line.strip()
        ]

    @property
    def registered_parsers(self) -> List[str]:
        """Get list of registered parser names."""
        return [p.name for p in self._parsers]


# Global parser registry
parser_registry = ParserRegistry()


def register_parser(parser_class: Type[BaseParser]) -> Type[BaseParser]:
    """Decorator to register a parser class."""
    parser_registry.register_class(parser_class)
    return parser_class

