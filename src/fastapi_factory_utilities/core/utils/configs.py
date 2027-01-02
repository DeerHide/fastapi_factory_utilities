"""Provides utilities to handle configurations."""

from typing import Any, TypeVar, get_args

from pydantic import BaseModel, ValidationError
from pydantic_core import ErrorDetails, core_schema

from fastapi_factory_utilities.core.utils.importlib import get_path_file_in_package
from fastapi_factory_utilities.core.utils.yaml_reader import (
    UnableToReadYamlFileError,
    YamlFileReader,
)

GenericConfigBaseModelType = TypeVar("GenericConfigBaseModelType", bound=BaseModel)


class InputFreeValueError(ValueError):
    """A validator error whose text quotes no input value.

    The loader repeats the text of these only. Raise it from a validator when the
    message is built from constants and field names.
    """


# Built-in pydantic messages that can quote the input, or text raised by other code.
_QUOTING_ERROR_TYPES: frozenset[str] = frozenset(
    {
        "assertion_error",
        "bytes_invalid_encoding",
        "get_attribute_error",
        "iteration_error",
        "mapping_type",
        "timezone_offset",
        "union_tag_invalid",
        "uuid_parsing",
        "value_error",
    }
)
_INPUT_FREE_ERROR_TYPES: frozenset[str] = frozenset(get_args(core_schema.ErrorType)) - _QUOTING_ERROR_TYPES


class ConfigBaseException(BaseException):
    """Base exception for all the configuration exceptions."""

    pass


class UnableToReadConfigFileError(ConfigBaseException):
    """Exception raised when the configuration file cannot be read.

    Mainly used when the file is not found or the file is not a YAML file.
    """

    pass


class ValueErrorConfigError(ConfigBaseException):
    """Exception raised when the configuration object cannot be created.

    Mainly used when validation fails when creating the configuration object.
    """

    pass


def format_validation_errors(exception: ValidationError) -> str:
    """Format Pydantic validation errors into readable field-level lines.

    Args:
        exception (ValidationError): The validation error raised by Pydantic.

    Returns:
        str: One line per error, e.g. ``server.port: Input should be a valid integer``.
        Messages that may quote the input are replaced by the error type.
    """
    lines: list[str] = []
    for error in exception.errors(include_input=False, include_url=False):
        location: str = ".".join(str(part) for part in error["loc"])
        message: str = _input_free_message(error)
        lines.append(f"{location}: {message}")
    return "\n".join(lines)


def _input_free_message(error: ErrorDetails) -> str:
    """Return the error message, or a fixed one when it may quote the input."""
    if error["type"] in _INPUT_FREE_ERROR_TYPES or isinstance(error.get("ctx", {}).get("error"), InputFreeValueError):
        return error["msg"]
    return f"rejected ({error['type']}); details withheld, they may quote the value"


def build_config_from_file_in_package(
    package_name: str,
    filename: str,
    config_class: type[GenericConfigBaseModelType],
    yaml_base_key: str | None = None,
    *,
    error_type: type[Exception] | None = None,
) -> GenericConfigBaseModelType:
    """Build a configuration object from a file in a package.

    Environment injection is always on. Plugins pass ``error_type`` so read and
    validation failures become that plugin's config error and name the YAML key.

    Args:
        package_name: The application package that owns ``application.yaml``.
        filename: The filename.
        config_class: The configuration class.
        yaml_base_key: The base key in the YAML file.
        error_type: Optional plugin config error to raise instead of the generic
            config exceptions.

    Returns:
        The configuration object.

    Raises:
        UnableToReadConfigFileError: If ``package_name`` is empty, or the file
            cannot be read and ``error_type`` is unset.
        ValueErrorConfigError: If validation fails and ``error_type`` is unset.
        Exception: ``error_type`` when set.
    """
    if package_name == "":
        raise UnableToReadConfigFileError("PACKAGE_NAME is unset.")

    section: str = yaml_base_key or filename
    try:
        yaml_file_content: dict[str, Any] = YamlFileReader(
            file_path=get_path_file_in_package(
                filename=filename,
                package=package_name,
            ),
            yaml_base_key=yaml_base_key,
            use_environment_injection=True,
        ).read()
    except (FileNotFoundError, ImportError, UnableToReadYamlFileError, ValueError) as exception:
        if error_type is not None:
            raise error_type(f"Unable to read '{section}' configuration.") from exception
        raise UnableToReadConfigFileError("Unable to read the application configuration file.") from exception

    invalid: str
    try:
        return config_class(**yaml_file_content)
    except ValidationError as exception:
        formatted: str = format_validation_errors(exception)
        invalid = (
            f"Invalid '{section}' configuration:\n{formatted}"
            if error_type is not None
            else f"Invalid configuration values:\n{formatted}"
        )
    except ValueError as exception:
        prefix: str = (
            f"Invalid '{section}' configuration"
            if error_type is not None
            else "Unable to create the configuration model"
        )
        invalid = f"{prefix}: {type(exception).__name__}; details withheld, they may quote a value"

    # Raised outside the ``except`` blocks: neither ``__cause__`` nor ``__context__`` keeps the input.
    raise (error_type or ValueErrorConfigError)(invalid)
