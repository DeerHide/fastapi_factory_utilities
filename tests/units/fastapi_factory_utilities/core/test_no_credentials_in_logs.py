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
from aiobotocore.session import get_session
from fastapi import FastAPI
from pydantic import BaseModel, ValidationError, field_validator
from pydantic_core import Url

from fastapi_factory_utilities.core.app.config import RootConfig
from fastapi_factory_utilities.core.plugins.aiohttp_plugin.configs import HttpServiceDependencyConfig
from fastapi_factory_utilities.core.plugins.aiopika_plugin.configs import RabbitMQCredentialsConfig
from fastapi_factory_utilities.core.plugins.aiopika_plugin.exceptions import AiopikaPluginBaseError
from fastapi_factory_utilities.core.plugins.aiopika_plugin.plugins import AiopikaPlugin
from fastapi_factory_utilities.core.plugins.odm_plugin.configs import ODMConfig
from fastapi_factory_utilities.core.plugins.opentelemetry_plugin.builder import OpenTelemetryPluginBuilder
from fastapi_factory_utilities.core.plugins.opentelemetry_plugin.configs import OpenTelemetryConfig, ProtocolEnum
from fastapi_factory_utilities.core.plugins.redis_plugin.configs import RedisCredentialsConfig
from fastapi_factory_utilities.core.plugins.redis_plugin.plugins import RedisPlugin
from fastapi_factory_utilities.core.plugins.redis_plugin.urls import check_redis_url
from fastapi_factory_utilities.core.plugins.s3_plugin.configs import S3Config
from fastapi_factory_utilities.core.plugins.s3_plugin.plugins import S3Plugin
from fastapi_factory_utilities.core.plugins.taskiq_plugin.plugins import TaskiqPlugin
from fastapi_factory_utilities.core.services.status.services import StatusService
from fastapi_factory_utilities.core.utils.configs import ValueErrorConfigError, build_config_from_file_in_package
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
    """A rejected config section does not repeat its input."""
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

    assert f"Invalid '{section}'" in rendered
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


@pytest.mark.parametrize(
    ("config_class", "data"),
    [
        (RabbitMQCredentialsConfig, {"amqp_uri": AMQP_URL}),
        (RedisCredentialsConfig, {"uri": _URL}),
        (ODMConfig, {"url": PASSWORD}),
        (S3Config, {"secret_access_key": PASSWORD}),
        (OpenTelemetryConfig, {"endpoint": f"ftp://{USER}:{PASSWORD}@h"}),
        (HttpServiceDependencyConfig, {"ssl_keyfile_password": [PASSWORD]}),
        (RootConfig, {"csrf": {"secret": [PASSWORD]}}),
    ],
)
def test_direct_validation_error_quotes_no_input(config_class: Any, data: dict[str, Any]) -> None:
    """The library models hide their input when a service builds them itself."""
    with pytest.raises(ValidationError) as raised:
        config_class(**data)

    assert "input_value" not in str(raised.value)
    _assert_clean(str(raised.value))


class _ServiceConfig(BaseModel):
    """A service's own model: it does not set ``hide_input_in_errors``."""

    client_id: str
    client_secret: str
    mode: str = "a"

    @field_validator("mode")
    @classmethod
    def check_mode(cls, value: str) -> str:
        if value != "a":
            raise ValueError(f"unknown mode {value}")
        return value


class _RaisingConfig(BaseModel):
    """A model whose constructor raises a plain ``ValueError``."""

    client_secret: str

    def __init__(self, **data: Any) -> None:
        raise ValueError(f"cannot use {data}")


@pytest.mark.parametrize(
    "case",
    [
        (_ServiceConfig, f"svc:\n  client_secret: {PASSWORD}\n", "client_id: Field required"),
        (
            _ServiceConfig,
            f"svc:\n  client_id: x\n  client_secret: x\n  mode: {PASSWORD}\n",
            "mode: rejected (value_error)",
        ),
        (_RaisingConfig, f"svc:\n  client_secret: {PASSWORD}\n", "ValueError"),
    ],
)
@pytest.mark.parametrize("error_type", [RuntimeError, None])
def test_loader_sanitises_any_model(
    logs: _Logs,
    tmp_path: Path,
    case: tuple[Any, str, str],
    error_type: type[Exception] | None,
) -> None:
    """The loader does not depend on the model to keep input out of its errors."""
    config_class, yaml_content, expected = case
    path = tmp_path / "application.yaml"
    path.write_text(yaml_content, encoding="utf-8")

    with patch(
        "fastapi_factory_utilities.core.utils.configs.get_path_file_in_package",
        return_value=path,
    ):
        with pytest.raises(error_type or ValueErrorConfigError) as raised:
            build_config_from_file_in_package(
                package_name="test",
                filename="application.yaml",
                config_class=config_class,
                yaml_base_key="svc",
                error_type=error_type,
            )

    assert expected in str(raised.value)
    assert raised.value.__cause__ is None
    assert raised.value.__context__ is None
    _assert_clean(_render(raised.value))


def test_loader_keeps_library_validator_reasons(tmp_path: Path) -> None:
    """A message the library builds from field names is still reported."""
    path = tmp_path / "application.yaml"
    path.write_text("odm:\n  uri: mongodb://h\n  csfle_enabled: true\n", encoding="utf-8")

    with patch(
        "fastapi_factory_utilities.core.utils.configs.get_path_file_in_package",
        return_value=path,
    ):
        with pytest.raises(ValueErrorConfigError, match="requires the following fields to be set: csfle_vault_address"):
            build_config_from_file_in_package(
                package_name="test", filename="application.yaml", config_class=ODMConfig, yaml_base_key="odm"
            )


@pytest.mark.parametrize("protocol", [ProtocolEnum.OTLP_GRPC, ProtocolEnum.OTLP_HTTP])
@pytest.mark.parametrize(
    ("build", "exporter"),
    [("build_tracer_provider", "OTLPSpanExporter"), ("build_meter_provider", "OTLPMetricExporter")],
)
def test_otlp_endpoint_userinfo(build: str, exporter: str, protocol: ProtocolEnum) -> None:
    """The gRPC exporters get no userinfo; HTTP keeps it, as it authenticates with it."""
    builder = OpenTelemetryPluginBuilder(
        application=_application(),
        settings=OpenTelemetryConfig(
            activate=True, endpoint=Url(f"http://{USER}:{PASSWORD}@127.0.0.1:9999"), protocol=protocol
        ),
    )
    suffix = "GRPC" if protocol == ProtocolEnum.OTLP_GRPC else "HTTP"
    module = "fastapi_factory_utilities.core.plugins.opentelemetry_plugin.builder"
    builder._resource = MagicMock()

    with (
        patch(f"{module}.{exporter}{suffix}") as exporter_class,
        patch(f"{module}.PeriodicExportingMetricReader"),
        patch(f"{module}.BatchSpanProcessor"),
        patch(f"{module}.TracerProvider"),
        patch(f"{module}.MeterProvider"),
        patch(f"{module}.set_tracer_provider"),
        patch(f"{module}.set_meter_provider"),
        patch(f"{module}.set_global_textmap"),
    ):
        getattr(builder, build)()

    endpoint: str = exporter_class.call_args.kwargs["endpoint"]
    if protocol == ProtocolEnum.OTLP_GRPC:
        assert endpoint == "http://127.0.0.1:9999/"
    else:
        assert f"{USER}:{PASSWORD}@" in endpoint


async def test_s3_request_headers_are_not_logged(logs: _Logs) -> None:
    """After the S3 plugin loads, botocore does not print ``Authorization`` headers."""
    levels = {name: logging.getLogger(name).level for name in ("botocore", "aiobotocore")}
    for name in levels:
        logging.getLogger(name).setLevel(logging.NOTSET)
    plugin = S3Plugin(
        s3_config=S3Config(
            endpoint_url="http://127.0.0.1:1",
            access_key_id=USER,
            secret_access_key=PASSWORD,
            buckets={"main": "bucket"},
        )
    )
    plugin.set_application(_application())

    try:
        plugin.on_load()
        async with get_session().create_client(
            "s3",
            endpoint_url="http://127.0.0.1:1",
            aws_access_key_id=USER,
            aws_secret_access_key=PASSWORD,
            region_name="us-east-1",
        ) as client:
            with pytest.raises(Exception, match="Could not connect"):
                await client.head_bucket(Bucket="bucket")
        output = logs.read()
    finally:
        for name, level in levels.items():
            logging.getLogger(name).setLevel(level)

    assert "Authorization" not in output
    assert USER not in output


@pytest.mark.parametrize(
    "url",
    [
        f"redis://{USER}:12345/{PASSWORD}@127.0.0.1:1/0",
        f"rediss://{USER}:12345#{PASSWORD}@127.0.0.1:1/0",
    ],
)
async def test_redis_url_with_digits_before_unescaped_character(logs: _Logs, url: str) -> None:
    """A URL that parses but reads the password as the port is rejected."""
    plugin = RedisPlugin(name_suffix="svc", redis_credentials_config=RedisCredentialsConfig(url=url))
    plugin.set_application(_application())

    with pytest.raises(ValueError, match="Invalid Redis URL") as raised:
        await plugin.on_startup()

    rendered = _render(raised.value) + logs.read()
    assert "12345" not in rendered
    _assert_clean(rendered)


@pytest.mark.parametrize(
    "url",
    [
        "redis://localhost:6379/0",
        "redis://user:p%40ss%2Fword@localhost:6379/0",
        "redis://localhost:6379/0?client_name=a@b",
        "unix:///tmp/dir@1/redis.sock",
        "unix://user:secret@/tmp/redis.sock?db=1",
    ],
)
def test_redis_valid_urls_pass(url: str) -> None:
    """Valid URLs are still accepted."""
    check_redis_url(url)


def test_taskiq_unrelated_value_error_is_unchanged() -> None:
    """Only the URL check replaces errors."""
    plugin = TaskiqPlugin(
        name_suffix="svc", redis_credentials_config=RedisCredentialsConfig(url="redis://localhost:6379/0")
    )
    plugin.set_application(_application())
    error = ValueError("something else")

    with patch.object(plugin._scheduler_component, "configure", side_effect=error):
        with pytest.raises(ValueError) as raised:
            plugin.on_load()

    assert raised.value is error
