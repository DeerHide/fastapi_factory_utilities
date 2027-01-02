"""Provide the configuration for the app server."""

from typing import Any, ClassVar, Generic, Literal, Self, TypeVar, get_args

from pydantic import BaseModel, ConfigDict, Field, model_validator

from fastapi_factory_utilities.core.app.exceptions import ConfigBuilderError
from fastapi_factory_utilities.core.utils.configs import (
    InputFreeValueError,
    UnableToReadConfigFileError,
    ValueErrorConfigError,
    build_config_from_file_in_package,
)
from fastapi_factory_utilities.core.utils.log import LoggingConfig, LogModeEnum

from .enums import EnvironmentEnum


def default_allow_all() -> list[str]:
    """Default allow all (methods/headers only; never use for origins with credentials)."""
    return ["*"]


class AppCsrfConfig(BaseModel):
    """App CSRF config."""

    model_config: ClassVar[ConfigDict] = ConfigDict(extra="forbid", hide_input_in_errors=True)

    secret: str
    cookie_samesite: Literal["Lax", "Strict", "None"] = "Strict"
    cookie_secure: bool = True


class CorsConfig(BaseModel):
    """CORS configuration.

    Deny-by-default: empty ``allow_origins`` and ``allow_credentials=False``.
    ``FastAPIBuilder`` only installs CORS middleware when ``allow_origins`` is
    non-empty. Combining ``"*"`` with ``allow_credentials=True`` is rejected —
    that pair makes Starlette reflect arbitrary ``Origin`` values.
    """

    allow_origins: list[str] = Field(
        default_factory=list,
        description="Allowed origins (empty = CORS middleware not installed)",
    )
    allow_credentials: bool = Field(default=False, description="Allow credentials")
    allow_methods: list[str] = Field(default_factory=default_allow_all, description="Allowed methods")
    allow_headers: list[str] = Field(default_factory=default_allow_all, description="Allowed headers")
    expose_headers: list[str] = Field(default_factory=list, description="Exposed headers")
    max_age: int = Field(default=600, description="Max age")

    @model_validator(mode="after")
    def reject_wildcard_origins_with_credentials(self) -> Self:
        """Reject credentialed CORS with a wildcard origin.

        Browsers forbid ``Access-Control-Allow-Origin: *`` with credentials;
        Starlette instead reflects the request ``Origin``, which is unsafe.

        Returns:
            The validated configuration.

        Raises:
            ValueError: If ``allow_origins`` contains ``*`` and credentials are enabled.
        """
        if self.allow_credentials and "*" in self.allow_origins:
            raise InputFreeValueError(
                "CORS allow_origins cannot include '*' when allow_credentials is True; list explicit origins instead"
            )
        return self


class ServerConfig(BaseModel):
    """Server configuration."""

    # Pydantic configuration
    model_config: ClassVar[ConfigDict] = ConfigDict(frozen=True, extra="forbid")

    # Server configuration mainly used by Uvicorn
    host: str = Field(default="0.0.0.0", description="Server host")
    port: int = Field(default=8000, description="Server port")
    workers: int = Field(default=1, description="Number of workers")


class DevelopmentConfig(BaseModel):
    """Development configuration."""

    # Pydantic configuration
    model_config: ClassVar[ConfigDict] = ConfigDict(frozen=True, extra="forbid")

    # Development configuration
    debug: bool = Field(default=False, description="Debug mode")
    reload: bool = Field(default=False, description="Reload mode")


class DocsConfig(BaseModel):
    """Interactive docs and OpenAPI schema exposure.

    When ``enabled`` is ``None`` (default), docs are exposed only if
    ``application.environment`` is ``development``. Set ``enabled=True`` to
    force-on (e.g. staging) or ``enabled=False`` to force-off in any environment.
    """

    model_config: ClassVar[ConfigDict] = ConfigDict(frozen=True, extra="forbid")

    enabled: bool | None = Field(
        default=None,
        description="Expose /docs, /redoc, and /openapi.json. None = development only.",
    )


class BaseApplicationConfig(BaseModel):
    """Application configuration abstract class."""

    # Pydantic configuration
    model_config: ClassVar[ConfigDict] = ConfigDict(frozen=True, extra="forbid")

    # Application configuration
    # (mainly used for monitoring and information reporting)
    service_namespace: str = Field(description="Service namespace")
    environment: EnvironmentEnum = Field(description="Deployed environment")
    service_name: str = Field(description="Service name")
    description: str = Field(description="Service description")
    version: str = Field(description="Service version")
    # Root path for the application
    root_path: str = Field(default="", description="Root path")


class RootConfig(BaseModel):
    """Root configuration."""

    # Pydantic configuration
    # extra = Extra.ignore, to be able to add extra categories for your application purposes
    # hide_input_in_errors: pydantic reads it from the outermost model only, and ``csrf`` is secret.
    model_config: ClassVar[ConfigDict] = ConfigDict(frozen=True, extra="ignore", hide_input_in_errors=True)

    # Root configuration with all sub configurations
    application: BaseApplicationConfig = Field(description="Application configuration")
    server: ServerConfig = Field(description="Server configuration", default_factory=ServerConfig)
    cors: CorsConfig = Field(description="CORS configuration", default_factory=CorsConfig)
    docs: DocsConfig = Field(description="OpenAPI / docs exposure", default_factory=DocsConfig)
    development: DevelopmentConfig = Field(description="Development configuration", default_factory=DevelopmentConfig)
    csrf: AppCsrfConfig | None = Field(description="CSRF configuration", default=None)
    # Logging configuration
    logging: list[LoggingConfig] = Field(description="Logging configuration", default_factory=list)
    logging_mode: LogModeEnum = Field(default=LogModeEnum.CONSOLE, description="Log mode")


GenericConfig = TypeVar("GenericConfig", bound=BaseModel)


class GenericConfigBuilder(Generic[GenericConfig]):
    """Application configuration builder.

    This class is used to build the application configuration from a YAML file.
    It can be used to build any configuration model
    """

    DEFAULT_FILENAME: str = "application.yaml"
    DEFAULT_YAML_BASE_KEY: str | None = None

    def __init__(
        self,
        package_name: str,
        config_class: type[GenericConfig] | None = None,
        filename: str = DEFAULT_FILENAME,
        yaml_base_key: str | None = DEFAULT_YAML_BASE_KEY,
    ) -> None:
        """Instantiate the builder.

        Args:
            package_name (str): The package name.
            config_class (Type[AppConfigAbstract]): The configuration class.
            filename (str, optional): The filename. Defaults to DEFAULT_FILENAME.
            yaml_base_key (str, optional): The YAML base key. Defaults to DEFAULT_YAML_BASE_KEY.

        TODO: prevent the double definition of config_class and through the generic type
        """
        self.package_name: str = package_name
        generic_args: tuple[Any, ...] = get_args(self.__orig_bases__[0])  # type: ignore

        self.config_class: type[GenericConfig] = (  # pyright: ignore
            config_class if config_class is not None else generic_args[0]
        )
        self.filename: str = filename
        self.yaml_base_key: str | None = yaml_base_key

    def build(self) -> GenericConfig:
        """Build the configuration.

        Returns:
            GenericConfig: The configuration.

        Raises:
            ApplicationConfigFactoryException: Any error occurred
        """
        try:
            config: GenericConfig = build_config_from_file_in_package(
                package_name=self.package_name,
                config_class=self.config_class,
                filename=self.filename,
                yaml_base_key=self.yaml_base_key,
            )
        except UnableToReadConfigFileError as exception:
            raise ConfigBuilderError(
                message=str(exception),
                config_class=self.config_class,
                package=self.package_name,
                filename=self.filename,
            ) from exception
        except ValueErrorConfigError as exception:
            raise ConfigBuilderError(
                message=str(exception),
                config_class=self.config_class,
                package=self.package_name,
                filename=self.filename,
            ) from exception
        except Exception as exception:
            raise ConfigBuilderError(
                message=str(exception),
                config_class=self.config_class,
                package=self.package_name,
                filename=self.filename,
            ) from exception

        return config
