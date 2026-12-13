"""Test the setup.log module."""

import logging
from typing import Any
from unittest.mock import MagicMock, patch

import pytest
import structlog

from fastapi_factory_utilities.core.utils.log import (
    ProbeAccessLogFilter,
    _add_otel_trace_context,
    setup_log,
)


class TestSetupLog:
    """Various tests for the setup_log function."""

    @patch("structlog.configure")
    def test_structlog_has_been_configured(self, structlog_configure_mock: MagicMock) -> None:
        """Test that structlog has been configured.

        Args:
            structlog_configure_mock (MagicMock): The structlog.configure mock.
        """
        setup_log()

        # Called once and only once
        assert structlog_configure_mock.called
        assert structlog_configure_mock.call_count == 1

    def test_setup_log_attaches_probe_access_log_filter(self) -> None:
        """Test that setup_log attaches ProbeAccessLogFilter to the root handler."""
        setup_log()

        root_logger: logging.Logger = logging.getLogger()
        assert any(
            isinstance(log_filter, ProbeAccessLogFilter)
            for handler in root_logger.handlers
            for log_filter in handler.filters
        )


class TestContextvarsInLogs:
    """Request-scoped keys bound with structlog contextvars reach log lines."""

    def test_bound_contextvars_are_merged(self) -> None:
        """A key bound with ``bind_contextvars`` is part of the event dict."""
        with patch("structlog.configure") as configure:
            setup_log()
        processors = configure.call_args.kwargs["processors"]
        assert processors[0] is structlog.contextvars.merge_contextvars

        structlog.contextvars.clear_contextvars()
        try:
            structlog.contextvars.bind_contextvars(**{"velmios.auth.persona": "customer"})
            merged = processors[0](None, "info", {"event": "hello"})
        finally:
            structlog.contextvars.clear_contextvars()
        assert merged["velmios.auth.persona"] == "customer"


class TestAddOtelTraceContext:
    """Tests for the OpenTelemetry trace-id log processor."""

    def test_injects_ids_when_span_is_valid(self) -> None:
        """Valid span context yields lowercase hex trace_id and span_id."""
        span_context = MagicMock()
        span_context.is_valid = True
        span_context.trace_id = 0xABCDEF0123456789ABCDEF0123456789
        span_context.span_id = 0x0123456789ABCDEF
        span = MagicMock()
        span.get_span_context.return_value = span_context

        event_dict: dict[str, Any] = {"event": "hello"}
        with patch(
            "fastapi_factory_utilities.core.utils.log.get_current_span",
            return_value=span,
        ):
            result = _add_otel_trace_context(None, None, event_dict)

        assert result["trace_id"] == "abcdef0123456789abcdef0123456789"
        assert result["span_id"] == "0123456789abcdef"

    def test_skips_ids_when_span_is_invalid(self) -> None:
        """Invalid span leaves the event dict untouched."""
        span_context = MagicMock()
        span_context.is_valid = False
        span = MagicMock()
        span.get_span_context.return_value = span_context

        event_dict: dict[str, Any] = {"event": "hello"}
        with patch(
            "fastapi_factory_utilities.core.utils.log.get_current_span",
            return_value=span,
        ):
            result = _add_otel_trace_context(None, None, event_dict)

        assert "trace_id" not in result
        assert "span_id" not in result


class TestProbeAccessLogFilter:
    """Tests for ProbeAccessLogFilter."""

    @pytest.mark.parametrize(
        ("logger_name", "message", "expected"),
        [
            (
                "uvicorn.access",
                '10.244.1.120:53658 - "GET /api/v1/sys/health HTTP/1.1" 200',
                False,
            ),
            (
                "uvicorn.access",
                '10.244.1.120:53666 - "GET /api/v1/sys/readiness HTTP/1.1" 200',
                False,
            ),
            (
                "hypercorn.access",
                '10.244.1.120:53658 - "GET /api/v1/sys/health HTTP/1.1" 200',
                False,
            ),
            (
                "granian.access",
                '10.244.1.120:53666 - "GET /api/v1/sys/readiness HTTP/1.1" 200',
                False,
            ),
            (
                "uvicorn.access",
                '10.244.1.120:53658 - "GET /api/v1/sys/health HTTP/1.1" 500',
                True,
            ),
            (
                "uvicorn.access",
                '10.244.1.120:53666 - "GET /api/v1/sys/readiness HTTP/1.1" 500',
                True,
            ),
            (
                "uvicorn.access",
                '10.244.1.120:53658 - "GET /api/v1/sys/health/components HTTP/1.1" 200',
                True,
            ),
            (
                "uvicorn.access",
                '10.244.1.120:53658 - "GET /api/v1/other HTTP/1.1" 200',
                True,
            ),
            (
                "myapp.service",
                "any message",
                True,
            ),
        ],
    )
    def test_filter_probe_access_logs(self, logger_name: str, message: str, expected: bool) -> None:
        """Test filtering of probe access log lines.

        Args:
            logger_name (str): The logger name for the record.
            message (str): The log message.
            expected (bool): Whether the record should pass the filter.
        """
        log_filter = ProbeAccessLogFilter()
        record = logging.LogRecord(
            name=logger_name,
            level=logging.INFO,
            pathname=__file__,
            lineno=1,
            msg=message,
            args=(),
            exc_info=None,
        )

        assert log_filter.filter(record) is expected
