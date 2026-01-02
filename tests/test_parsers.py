"""Tests for log parsers."""

import pytest
from datetime import datetime

from src.parsers.base import parser_registry, ParsedLog
from src.parsers.json_parser import JSONParser
from src.parsers.syslog import SyslogParser
from src.parsers.apache import ApacheAccessParser


class TestJSONParser:
    """Tests for JSON log parser."""

    def test_can_parse_valid_json(self):
        parser = JSONParser()
        assert parser.can_parse('{"message": "test"}')
        assert parser.can_parse('{"level": "info", "msg": "hello"}')

    def test_cannot_parse_invalid_json(self):
        parser = JSONParser()
        assert not parser.can_parse("plain text log")
        assert not parser.can_parse("{incomplete json")

    def test_parse_basic_json(self):
        parser = JSONParser()
        result = parser.parse('{"message": "Test message", "level": "error"}')

        assert isinstance(result, ParsedLog)
        assert result.message == "Test message"
        assert result.level == "ERROR"
        assert result.parse_success

    def test_parse_json_with_timestamp(self):
        parser = JSONParser()
        log = '{"message": "test", "timestamp": "2024-01-15T10:30:00Z"}'
        result = parser.parse(log)

        assert result.timestamp.year == 2024
        assert result.timestamp.month == 1
        assert result.timestamp.day == 15


class TestSyslogParser:
    """Tests for Syslog parser."""

    def test_can_parse_rfc3164(self):
        parser = SyslogParser()
        log = "<34>Oct 11 22:14:15 mymachine su: test message"
        assert parser.can_parse(log)

    def test_can_parse_rfc5424(self):
        parser = SyslogParser()
        log = "<34>1 2023-10-11T22:14:15.003Z mymachine app - ID47 - test"
        assert parser.can_parse(log)

    def test_parse_rfc3164(self):
        parser = SyslogParser()
        log = "<34>Oct 11 22:14:15 mymachine su: 'su root' failed"
        result = parser.parse(log)

        assert result.hostname == "mymachine"
        assert result.service == "su"
        assert "failed" in result.message

    def test_priority_decoding(self):
        parser = SyslogParser()
        # Priority 34 = facility 4 (auth), severity 2 (critical)
        facility, severity = parser._decode_priority(34)
        assert facility == 4
        assert severity == 2


class TestApacheAccessParser:
    """Tests for Apache access log parser."""

    def test_can_parse_combined_format(self):
        parser = ApacheAccessParser()
        log = '127.0.0.1 - - [10/Oct/2023:13:55:36 -0700] "GET /index.html HTTP/1.1" 200 2326 "-" "Mozilla/5.0"'
        assert parser.can_parse(log)

    def test_parse_access_log(self):
        parser = ApacheAccessParser()
        log = '192.168.1.1 - john [10/Oct/2023:13:55:36 -0700] "GET /api/users HTTP/1.1" 200 1234'
        result = parser.parse(log)

        assert result.parsed_fields["ip_address"] == "192.168.1.1"
        assert result.parsed_fields["method"] == "GET"
        assert result.parsed_fields["path"] == "/api/users"
        assert result.parsed_fields["status_code"] == 200

    def test_error_status_code_level(self):
        parser = ApacheAccessParser()
        log = '127.0.0.1 - - [10/Oct/2023:13:55:36 -0700] "GET /error HTTP/1.1" 500 0'
        result = parser.parse(log)

        assert result.level == "ERROR"


class TestParserRegistry:
    """Tests for parser registry."""

    def test_registry_has_parsers(self):
        assert len(parser_registry.registered_parsers) > 0
        assert "json" in parser_registry.registered_parsers
        assert "syslog" in parser_registry.registered_parsers

    def test_auto_detection_json(self):
        log = '{"level": "info", "message": "test"}'
        parsed = parser_registry.parse(log)

        assert parsed.parser_used == "json"

    def test_auto_detection_syslog(self):
        log = "<34>Oct 11 22:14:15 host app: test message"
        parsed = parser_registry.parse(log)

        assert "syslog" in parsed.parser_used

    def test_fallback_to_generic(self):
        log = "Just a plain text log message without any format"
        parsed = parser_registry.parse(log)

        assert parsed.parser_used == "generic"
        assert parsed.message == log


if __name__ == "__main__":
    pytest.main([__file__, "-v"])

