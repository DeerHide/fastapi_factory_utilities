"""Connection credentials never reach the rendered logs or the library's exceptions.

Every value below is fake. Tests assert on the complete rendered output (all
fields, tracebacks and exception chains), not on one log field.
"""

import io
import logging
import re
import traceback
from collections.abc import Iterator
from pathlib import Path
from typing import Any
from unittest.mock import MagicMock, patch

import pytest
import structlog
from fastapi import FastAPI
from pydantic_core import Url

from fastapi_factory_utilities.core.app.config import RootConfig
from fastapi_factory_utilities.core.plugins.aiohttp_plugin.configs import HttpServiceDependencyConfig
from fastapi_factory_utilities.core.plugins.aiopika_plugin.configs import RabbitMQCredentialsConfig
from fastapi_factory_utilities.core.plugins.aiopika_plugin.exceptions import AiopikaPluginBaseError
from fastapi_factory_utilities.core.plugins.aiopika_plugin.plugins import AiopikaPlugin
from fastapi_factory_utilities.core.plugins.odm_plugin.configs import ODMConfig
from fastapi_factory_utilities.core.plugins.opentelemetry_plugin.configs import OpenTelemetryConfig
from fastapi_factory_utilities.core.plugins.redis_plugin.configs import RedisCredentialsConfig
from fastapi_factory_utilities.core.plugins.redis_plugin.plugins import RedisPlugin
from fastapi_factory_utilities.core.plugins.s3_plugin.configs import S3Config
from fastapi_factory_utilities.core.plugins.taskiq_plugin.plugins import TaskiqPlugin
from fastapi_factory_utilities.core.services.status.services import StatusService
from fastapi_factory_utilities.core.utils.configs import build_config_from_file_in_package
from fastapi_factory_utilities.core.utils.log import LogModeEnum, setup_log

USER: str = "zzfakeuser"
PASSWORD: str = "zzFakePassw0rd"
AMQP_URL: str = f"amqp://{USER}:{PASSWORD}@127.0.0.1:1/vhost?name=zzfakequery"

_ANSI = re.compile(r"\x1b\[[0-9;]*m")
_logger = structlog.get_logger(__name__)


class _Logs:
    """Everything written by the configured logging stack."""

    def __init__(self, stream: io.StringIO, capsys: pytest.CaptureFixture[str]) -> None:
        self._stream = stream
        self._capsys = capsys

    def read(self) -> str:
        captured = self._capsys.readouterr()
        return _ANSI.sub("", self._stream.getvalue() + captured.out + captured.err)


@pytest.fixture(params=[LogModeEnum.CONSOLE, LogModeEnum.JSON])
def logs(request: pytest.FixtureRequest, capsys: pytest.CaptureFixture[str]) -> Iterator[_Logs]:
    """Set up the library's real logging and collect its rendered output."""
    root: logging.Logger = logging.getLogger()
    handlers: list[logging.Handler] = root.handlers[:]
    level: int = root.level
    root.handlers.clear()
    setup_log(mode=request.param)
    stream = io.StringIO()
    handler = root.handlers[0]
    assert isinstance(handler, logging.StreamHandler)
    handler.setStream(stream)
    yield _Logs(stream, capsys)
    root.handlers[:] = handlers
    root.setLevel(level)
    structlog.reset_defaults()


def _assert_clean(output: str) -> None:
    assert USER not in output
    assert PASSWORD not in output
    assert "zzfakequery" not in output


def _application() -> MagicMock:
    application = MagicMock()
    application.PACKAGE_NAME = "test"
    application.plugins = []
    application.get_asgi_app.return_value = FastAPI()
    application.get_status_service.return_value = StatusService()
    return application


def _render(exception: BaseException) -> str:
    return "".join(traceback.format_exception(exception))


def test_traceback_does_not_render_frame_locals(logs: _Logs) -> None:
    """A logged exception does not dump the variables of the frames it crossed."""

    def fail() -> None:
        local_value: str = f"{USER}:{PASSWORD}"
        raise RuntimeError(f"boom {len(local_value)}")

    try:
        fail()
    except RuntimeError:
        _logger.exception("It failed.")

    output = logs.read()
    assert "It failed." in output
    _assert_clean(output)


async def test_aiopika_startup_success(logs: _Logs) -> None:
    """The connected line names host, port and virtual host, and nothing secret."""

    async def factory(**_kwargs: object) -> MagicMock:
        return MagicMock()

    plugin = AiopikaPlugin(
        rabbitmq_credentials_config=RabbitMQCredentialsConfig(amqp_url=Url(AMQP_URL)),
        connection_factory=factory,
    )
    plugin.set_application(_application())
    await plugin.on_startup()

    output = logs.read()
    assert "Aiopika plugin connected to the AMQP server." in output
    for field in ("host", "port", "virtual_host"):
        assert field in output
    assert "127.0.0.1" in output
    assert "vhost" in output
    _assert_clean(output)


async def test_aiopika_connection_failure(logs: _Logs) -> None:
    """A connection failure logged with its traceback holds no credential."""

    async def factory(**_kwargs: object) -> MagicMock:
        raise ConnectionError("refused")

    plugin = AiopikaPlugin(
        rabbitmq_credentials_config=RabbitMQCredentialsConfig(amqp_url=Url(AMQP_URL)),
        connection_factory=factory,
    )
    plugin.set_application(_application())
    try:
        await plugin.on_startup()
    except AiopikaPluginBaseError as exception:
        assert PASSWORD not in _render(exception)
        _logger.exception("Startup failed.")

    output = logs.read()
    assert "Startup failed." in output
    _assert_clean(output)


async def test_aiopika_real_connection_failure_hides_password(logs: _Logs) -> None:
    """Same with the real AMQP client.

    Only the password is checked: aio-pika's own DEBUG lines name the user.
    """
    plugin = AiopikaPlugin(rabbitmq_credentials_config=RabbitMQCredentialsConfig(amqp_url=Url(AMQP_URL)))
    plugin.set_application(_application())
    try:
        await plugin.on_startup()
    except AiopikaPluginBaseError as exception:
        assert PASSWORD not in _render(exception)
        _logger.exception("Startup failed.")

    output = logs.read()
    assert "Startup failed." in output
    assert PASSWORD not in output


_URL: str = f"redis://{USER}:{PASSWORD}@127.0.0.1:1/0"


@pytest.mark.parametrize(
    ("config_class", "section", "yaml_content"),
    [
        (RabbitMQCredentialsConfig, "aiopika", f"aiopika:\n  amqp_uri: {AMQP_URL}\n"),
        (RabbitMQCredentialsConfig, "aiopika", f"aiopika:\n  amqp_url: http://{USER}:{PASSWORD}@h\n"),
        (RedisCredentialsConfig, "redis", f"redis:\n  uri: {_URL}\n"),
        (ODMConfig, "odm", f"odm:\n  url: mongodb://{USER}:{PASSWORD}@h\n"),
        (ODMConfig, "odm", f"odm:\n  uri: mongodb://{USER}:{PASSWORD}@h\n  csfle_enabled: true\n"),
        (S3Config, "s3", f"s3:\n  access_key_id: {USER}\n  secret_access_key: {PASSWORD}\n"),
        (OpenTelemetryConfig, "otel", f"otel:\n  endpoint: ftp://{USER}:{PASSWORD}@h\n"),
        (HttpServiceDependencyConfig, "http", f"http:\n  ssl_keyfile_password: [{PASSWORD}]\n"),
        (RootConfig, "root", f"root:\n  csrf:\n    secret: {PASSWORD}\n    extra: {PASSWORD}\n"),
    ],
)
def test_invalid_configuration(logs: _Logs, tmp_path: Path, config_class: Any, section: str, yaml_content: str) -> None:
    """A rejected config section does not repeat its input, even through ``__cause__``."""
    path = tmp_path / "application.yaml"
    path.write_text(yaml_content, encoding="utf-8")

    with patch(
        "fastapi_factory_utilities.core.utils.configs.get_path_file_in_package",
        return_value=path,
    ):
        try:
            build_config_from_file_in_package(
                package_name="test",
                filename="application.yaml",
                config_class=config_class,
                yaml_base_key=section,
                error_type=RuntimeError,
            )
        except RuntimeError as exception:
            rendered = _render(exception)
            _logger.exception("Bad configuration.")

    assert "validation error" in rendered
    # pydantic truncates long inputs, so also check that no input is quoted at all.
    assert "input_value" not in rendered
    _assert_clean(rendered)
    _assert_clean(logs.read())


@pytest.mark.parametrize(
    "yaml_content",
    # An unquoted password starting with ``*`` or ``!`` is quoted by the parser's message.
    [f"redis:\n  url: *{PASSWORD}\n", f"redis:\n  url: !{PASSWORD}\n"],
)
def test_unparsable_yaml(logs: _Logs, tmp_path: Path, yaml_content: str) -> None:
    """A YAML syntax error names the position, not the offending line."""
    path = tmp_path / "application.yaml"
    path.write_text(yaml_content, encoding="utf-8")

    with patch(
        "fastapi_factory_utilities.core.utils.configs.get_path_file_in_package",
        return_value=path,
    ):
        try:
            build_config_from_file_in_package(
                package_name="test",
                filename="application.yaml",
                config_class=RedisCredentialsConfig,
                yaml_base_key="redis",
                error_type=RuntimeError,
            )
        except RuntimeError as exception:
            rendered = _render(exception)
            _logger.exception("Bad configuration.")

    assert "line " in rendered
    _assert_clean(rendered)
    _assert_clean(logs.read())


# An unescaped "/" in the password makes redis-py read the start of it as the port.
_UNESCAPED_URL: str = f"redis://{USER}:{PASSWORD}/tail@127.0.0.1:1/0"


async def test_redis_unparsable_url(logs: _Logs) -> None:
    """A Redis URL redis-py cannot parse is not quoted back."""
    plugin = RedisPlugin(name_suffix="svc", redis_credentials_config=RedisCredentialsConfig(url=_UNESCAPED_URL))
    plugin.set_application(_application())

    with pytest.raises(ValueError, match="Invalid Redis URL") as raised:
        await plugin.on_startup()

    _assert_clean(_render(raised.value))
    output = logs.read()
    assert "Redis plugin failed to start." in output
    _assert_clean(output)


def test_taskiq_unparsable_url(logs: _Logs) -> None:
    """The Taskiq backend does not quote the URL back either."""
    plugin = TaskiqPlugin(name_suffix="svc", redis_credentials_config=RedisCredentialsConfig(url=_UNESCAPED_URL))
    plugin.set_application(_application())

    try:
        plugin.on_load()
    except ValueError as exception:
        rendered = _render(exception)
        _logger.exception("Startup failed.")

    assert "Invalid Redis URL" in rendered
    _assert_clean(rendered)
    _assert_clean(logs.read())
