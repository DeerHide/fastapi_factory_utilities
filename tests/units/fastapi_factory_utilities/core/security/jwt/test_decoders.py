"""Unit tests for the JWT decoders."""

import datetime
from typing import Any
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from jwt import InvalidTokenError
from jwt.api_jwk import PyJWK
from pydantic import ValidationError

from fastapi_factory_utilities.core.security.jwt.configs import JWTBearerAuthenticationConfig
from fastapi_factory_utilities.core.security.jwt.decoders import (
    GenericJWTBearerTokenDecoder,
    JWTBearerTokenDecoderAbstract,
    decode_jwt_token_payload,
)
from fastapi_factory_utilities.core.security.jwt.exceptions import InvalidJWTError, InvalidJWTPayploadError
from fastapi_factory_utilities.core.security.jwt.objects import JWTPayload
from fastapi_factory_utilities.core.security.jwt.stores import JWKStoreAbstract
from fastapi_factory_utilities.core.security.types import JWTToken, OAuth2Issuer, OAuth2Subject


class TestDecodeJWTTokenPayload:
    """Various tests for the decode_jwt_token_payload function."""

    @pytest.fixture
    def mock_public_key(self) -> MagicMock:
        """Create a mock public key.

        Returns:
            MagicMock: A mock PyJWK object.
        """
        return MagicMock(spec=PyJWK)

    @pytest.fixture
    def jwt_token(self) -> JWTToken:
        """Create a JWT token.

        Returns:
            JWTToken: A JWT token.
        """
        return JWTToken("test.jwt.token")

    @pytest.fixture
    def minimal_config(self) -> JWTBearerAuthenticationConfig:
        """Create a minimal JWT bearer authentication config.

        Returns:
            JWTBearerAuthenticationConfig: A minimal config.
        """
        return JWTBearerAuthenticationConfig(
            authorized_audiences=["test-api"],
            authorized_algorithms=["RS256"],
            issuer=OAuth2Issuer("https://example.com"),
        )

    @pytest.fixture
    def config_with_issuer(self) -> JWTBearerAuthenticationConfig:
        """Create a JWT bearer authentication config with issuer.

        Returns:
            JWTBearerAuthenticationConfig: A config with issuer.
        """
        return JWTBearerAuthenticationConfig(
            authorized_audiences=["test-api"],
            authorized_algorithms=["RS256"],
            issuer=OAuth2Issuer("https://example.com"),
        )

    @pytest.fixture
    def config_with_audience(self) -> JWTBearerAuthenticationConfig:
        """Create a JWT bearer authentication config with authorized audiences.

        Returns:
            JWTBearerAuthenticationConfig: A config with authorized audiences.
        """
        return JWTBearerAuthenticationConfig(
            authorized_algorithms=["RS256"],
            authorized_audiences=["audience1", "audience2"],
            issuer=OAuth2Issuer("https://example.com"),
        )

    @pytest.fixture
    def config_with_all_options(self) -> JWTBearerAuthenticationConfig:
        """Create a JWT bearer authentication config with all options.

        Returns:
            JWTBearerAuthenticationConfig: A config with all options.
        """
        return JWTBearerAuthenticationConfig(
            authorized_algorithms=["RS256"],
            issuer=OAuth2Issuer("https://example.com"),
            authorized_audiences=["audience1", "audience2"],
        )

    @pytest.fixture
    def decoded_payload(self) -> dict[str, Any]:
        """Create a decoded JWT payload.

        Returns:
            dict[str, Any]: A decoded JWT payload.
        """
        now = datetime.datetime.now(tz=datetime.UTC)
        return {
            "scope": "read write",
            "aud": "test_audience",
            "iss": "https://example.com",
            "exp": int(now.timestamp()) + 3600,
            "iat": int(now.timestamp()),
            "nbf": int(now.timestamp()),
            "sub": "test_subject",
        }

    @pytest.mark.asyncio
    async def test_decode_with_minimal_config(
        self,
        jwt_token: JWTToken,
        mock_public_key: MagicMock,
        minimal_config: JWTBearerAuthenticationConfig,
        decoded_payload: dict[str, Any],
    ) -> None:
        """Test decoding with minimal configuration.

        Args:
            jwt_token (JWTToken): The JWT token.
            mock_public_key (MagicMock): The mock public key.
            minimal_config (JWTBearerAuthenticationConfig): The minimal config.
            decoded_payload (dict[str, Any]): The decoded payload.
        """
        with patch("fastapi_factory_utilities.core.security.jwt.decoders.decode") as mock_decode:
            mock_decode.return_value = decoded_payload

            result = await decode_jwt_token_payload(
                jwt_token=jwt_token,
                public_key=mock_public_key,
                jwt_bearer_authentication_config=minimal_config,
            )

            assert result == decoded_payload
            mock_decode.assert_called_once_with(
                jwt=jwt_token,
                key=mock_public_key,
                algorithms=minimal_config.authorized_algorithms,
                options={"verify_signature": True},
                issuer=minimal_config.issuer,
                audience=minimal_config.authorized_audiences,
            )

    @pytest.mark.asyncio
    async def test_decode_with_issuer(
        self,
        jwt_token: JWTToken,
        mock_public_key: MagicMock,
        config_with_issuer: JWTBearerAuthenticationConfig,
        decoded_payload: dict[str, Any],
    ) -> None:
        """Test decoding with issuer configuration.

        Args:
            jwt_token (JWTToken): The JWT token.
            mock_public_key (MagicMock): The mock public key.
            config_with_issuer (JWTBearerAuthenticationConfig): The config with issuer.
            decoded_payload (dict[str, Any]): The decoded payload.
        """
        with patch("fastapi_factory_utilities.core.security.jwt.decoders.decode") as mock_decode:
            mock_decode.return_value = decoded_payload

            result = await decode_jwt_token_payload(
                jwt_token=jwt_token,
                public_key=mock_public_key,
                jwt_bearer_authentication_config=config_with_issuer,
            )

            assert result == decoded_payload
            mock_decode.assert_called_once_with(
                jwt=jwt_token,
                key=mock_public_key,
                algorithms=config_with_issuer.authorized_algorithms,
                options={"verify_signature": True},
                issuer=config_with_issuer.issuer,
                audience=config_with_issuer.authorized_audiences,
            )

    @pytest.mark.asyncio
    async def test_decode_with_audience(
        self,
        jwt_token: JWTToken,
        mock_public_key: MagicMock,
        config_with_audience: JWTBearerAuthenticationConfig,
        decoded_payload: dict[str, Any],
    ) -> None:
        """Test decoding with authorized audiences configuration.

        Args:
            jwt_token (JWTToken): The JWT token.
            mock_public_key (MagicMock): The mock public key.
            config_with_audience (JWTBearerAuthenticationConfig): The config with authorized audiences.
            decoded_payload (dict[str, Any]): The decoded payload.
        """
        with patch("fastapi_factory_utilities.core.security.jwt.decoders.decode") as mock_decode:
            mock_decode.return_value = decoded_payload

            result = await decode_jwt_token_payload(
                jwt_token=jwt_token,
                public_key=mock_public_key,
                jwt_bearer_authentication_config=config_with_audience,
            )

            assert result == decoded_payload
            mock_decode.assert_called_once_with(
                jwt=jwt_token,
                key=mock_public_key,
                algorithms=config_with_audience.authorized_algorithms,
                options={"verify_signature": True},
                issuer=config_with_audience.issuer,
                audience=config_with_audience.authorized_audiences,
            )

    @pytest.mark.asyncio
    async def test_decode_with_subject(
        self,
        jwt_token: JWTToken,
        mock_public_key: MagicMock,
        minimal_config: JWTBearerAuthenticationConfig,
        decoded_payload: dict[str, Any],
    ) -> None:
        """Test decoding with subject.

        Args:
            jwt_token (JWTToken): The JWT token.
            mock_public_key (MagicMock): The mock public key.
            minimal_config (JWTBearerAuthenticationConfig): The minimal config.
            decoded_payload (dict[str, Any]): The decoded payload.
        """
        subject: OAuth2Subject = OAuth2Subject("test_subject")
        with patch("fastapi_factory_utilities.core.security.jwt.decoders.decode") as mock_decode:
            mock_decode.return_value = decoded_payload

            result = await decode_jwt_token_payload(
                jwt_token=jwt_token,
                public_key=mock_public_key,
                jwt_bearer_authentication_config=minimal_config,
                subject=subject,
            )

            assert result == decoded_payload
            mock_decode.assert_called_once_with(
                jwt=jwt_token,
                key=mock_public_key,
                algorithms=minimal_config.authorized_algorithms,
                options={"verify_signature": True},
                issuer=minimal_config.issuer,
                audience=minimal_config.authorized_audiences,
                subject=subject,
            )

    @pytest.mark.asyncio
    async def test_decode_with_all_options(
        self,
        jwt_token: JWTToken,
        mock_public_key: MagicMock,
        config_with_all_options: JWTBearerAuthenticationConfig,
        decoded_payload: dict[str, Any],
    ) -> None:
        """Test decoding with all options configured.

        Args:
            jwt_token (JWTToken): The JWT token.
            mock_public_key (MagicMock): The mock public key.
            config_with_all_options (JWTBearerAuthenticationConfig): The config with all options.
            decoded_payload (dict[str, Any]): The decoded payload.
        """
        subject: OAuth2Subject = OAuth2Subject("test_subject")
        with patch("fastapi_factory_utilities.core.security.jwt.decoders.decode") as mock_decode:
            mock_decode.return_value = decoded_payload

            result = await decode_jwt_token_payload(
                jwt_token=jwt_token,
                public_key=mock_public_key,
                jwt_bearer_authentication_config=config_with_all_options,
                subject=subject,
            )

            assert result == decoded_payload
            mock_decode.assert_called_once_with(
                jwt=jwt_token,
                key=mock_public_key,
                algorithms=config_with_all_options.authorized_algorithms,
                options={"verify_signature": True},
                issuer=config_with_all_options.issuer,
                audience=config_with_all_options.authorized_audiences,
                subject=subject,
            )

    @pytest.mark.asyncio
    async def test_decode_rejects_key_issuer_different_from_config_issuer(
        self,
        jwt_token: JWTToken,
        mock_public_key: MagicMock,
        minimal_config: JWTBearerAuthenticationConfig,
    ) -> None:
        """A signing key owned by another issuer is rejected before decoding.

        Guards a shared JWKS store (several authorization servers) from letting one
        issuer's tokens authenticate against another issuer's configuration.

        Args:
            jwt_token (JWTToken): The JWT token.
            mock_public_key (MagicMock): The mock public key.
            minimal_config (JWTBearerAuthenticationConfig): The config (has different issuer).
        """
        other_issuer: OAuth2Issuer = OAuth2Issuer("https://explicit-issuer.example")
        with patch("fastapi_factory_utilities.core.security.jwt.decoders.decode") as mock_decode:
            with pytest.raises(InvalidJWTError, match="configured issuer"):
                await decode_jwt_token_payload(
                    jwt_token=jwt_token,
                    public_key=mock_public_key,
                    jwt_bearer_authentication_config=minimal_config,
                    issuer=other_issuer,
                )
            mock_decode.assert_not_called()

    @pytest.mark.asyncio
    async def test_decode_with_matching_key_issuer_uses_config_issuer(
        self,
        jwt_token: JWTToken,
        mock_public_key: MagicMock,
        minimal_config: JWTBearerAuthenticationConfig,
        decoded_payload: dict[str, Any],
    ) -> None:
        """A key owned by the configured issuer decodes with ``iss`` pinned to the config.

        Args:
            jwt_token (JWTToken): The JWT token.
            mock_public_key (MagicMock): The mock public key.
            minimal_config (JWTBearerAuthenticationConfig): The config.
            decoded_payload (dict[str, Any]): The decoded payload.
        """
        with patch("fastapi_factory_utilities.core.security.jwt.decoders.decode") as mock_decode:
            mock_decode.return_value = decoded_payload
            result = await decode_jwt_token_payload(
                jwt_token=jwt_token,
                public_key=mock_public_key,
                jwt_bearer_authentication_config=minimal_config,
                issuer=minimal_config.issuer,
            )
            assert result == decoded_payload
            assert mock_decode.call_args.kwargs["issuer"] == minimal_config.issuer

    @pytest.mark.asyncio
    async def test_decode_raises_invalid_jwt_error_on_invalid_token(
        self,
        jwt_token: JWTToken,
        mock_public_key: MagicMock,
        minimal_config: JWTBearerAuthenticationConfig,
    ) -> None:
        """Test that InvalidJWTError is raised when decode raises InvalidTokenError.

        Args:
            jwt_token (JWTToken): The JWT token.
            mock_public_key (MagicMock): The mock public key.
            minimal_config (JWTBearerAuthenticationConfig): The minimal config.
        """
        with patch("fastapi_factory_utilities.core.security.jwt.decoders.decode") as mock_decode:
            mock_decode.side_effect = InvalidTokenError("Invalid token")

            with pytest.raises(InvalidJWTError) as exc_info:
                await decode_jwt_token_payload(
                    jwt_token=jwt_token,
                    public_key=mock_public_key,
                    jwt_bearer_authentication_config=minimal_config,
                )

            assert "Failed to decode the JWT bearer token payload" in str(exc_info.value)
            assert exc_info.value.__cause__ is not None
            assert isinstance(exc_info.value.__cause__, InvalidTokenError)


class TestJWTBearerTokenDecoderAbstract:
    """Various tests for the JWTBearerTokenDecoderAbstract class."""

    def test_abstract_class_cannot_be_instantiated(self) -> None:
        """Test that the abstract class cannot be instantiated directly."""
        with pytest.raises(TypeError):
            JWTBearerTokenDecoderAbstract()  # type: ignore[abstract]

    def test_get_kid_from_jwt_unsafe_header_success(self) -> None:
        """Test that get_kid_from_jwt_unsafe_header returns the kid from the JWT header."""

        # Create a concrete implementation for testing
        class ConcreteDecoder(JWTBearerTokenDecoderAbstract[JWTPayload]):
            """Concrete implementation for testing."""

            async def decode_payload(self, jwt_token: JWTToken) -> JWTPayload:
                """Decode the JWT bearer token payload."""
                raise NotImplementedError()

        decoder = ConcreteDecoder()
        jwt_token = JWTToken("test.jwt.token")

        with patch("fastapi_factory_utilities.core.security.jwt.decoders.get_unverified_header") as mock_get_header:
            mock_get_header.return_value = {"kid": "test_kid_123"}

            result = decoder.get_kid_from_jwt_unsafe_header(jwt_token=jwt_token)

            assert result == "test_kid_123"
            mock_get_header.assert_called_once_with(jwt_token)

    def test_get_kid_from_jwt_unsafe_header_raises_invalid_jwt_error_on_missing_kid(self) -> None:
        """Test that get_kid_from_jwt_unsafe_header raises InvalidJWTError when kid is missing."""

        # Create a concrete implementation for testing
        class ConcreteDecoder(JWTBearerTokenDecoderAbstract[JWTPayload]):
            """Concrete implementation for testing."""

            async def decode_payload(self, jwt_token: JWTToken) -> JWTPayload:
                """Decode the JWT bearer token payload."""
                raise NotImplementedError()

        decoder = ConcreteDecoder()
        jwt_token = JWTToken("test.jwt.token")

        with patch("fastapi_factory_utilities.core.security.jwt.decoders.get_unverified_header") as mock_get_header:
            mock_get_header.return_value = {}  # No kid in header

            with pytest.raises(InvalidJWTError) as exc_info:
                decoder.get_kid_from_jwt_unsafe_header(jwt_token=jwt_token)

            assert "Failed to get the kid from the JWT header" in str(exc_info.value)
            assert exc_info.value.__cause__ is not None
            assert isinstance(exc_info.value.__cause__, KeyError)

    def test_get_kid_from_jwt_unsafe_header_raises_invalid_jwt_error_on_invalid_token(self) -> None:
        """Test that get_kid_from_jwt_unsafe_header raises InvalidJWTError on invalid token."""

        # Create a concrete implementation for testing
        class ConcreteDecoder(JWTBearerTokenDecoderAbstract[JWTPayload]):
            """Concrete implementation for testing."""

            async def decode_payload(self, jwt_token: JWTToken) -> JWTPayload:
                """Decode the JWT bearer token payload."""
                raise NotImplementedError()

        decoder = ConcreteDecoder()
        jwt_token = JWTToken("test.jwt.token")

        with patch("fastapi_factory_utilities.core.security.jwt.decoders.get_unverified_header") as mock_get_header:
            mock_get_header.side_effect = InvalidTokenError("Invalid token")

            with pytest.raises(InvalidJWTError) as exc_info:
                decoder.get_kid_from_jwt_unsafe_header(jwt_token=jwt_token)

            assert "Failed to get the kid from the JWT header" in str(exc_info.value)
            assert exc_info.value.__cause__ is not None
            assert isinstance(exc_info.value.__cause__, InvalidTokenError)


class TestGenericJWTBearerTokenDecoder:
    """Various tests for the GenericJWTBearerTokenDecoder class."""

    @pytest.fixture
    def mock_public_key(self) -> MagicMock:
        """Create a mock public key.

        Returns:
            MagicMock: A mock PyJWK object.
        """
        return MagicMock(spec=PyJWK)

    @pytest.fixture
    def jwt_token(self) -> JWTToken:
        """Create a JWT token.

        Returns:
            JWTToken: A JWT token.
        """
        return JWTToken("test.jwt.token")

    @pytest.fixture
    def jwt_config(self) -> JWTBearerAuthenticationConfig:
        """Create a JWT bearer authentication config.

        Returns:
            JWTBearerAuthenticationConfig: A JWT bearer authentication config.
        """
        return JWTBearerAuthenticationConfig(
            authorized_audiences=["test-api"],
            authorized_algorithms=["RS256"],
            issuer=OAuth2Issuer("https://example.com"),
        )

    @pytest.fixture
    def mock_jwks_store(self) -> MagicMock:
        """Create a mock JWKS store.

        Returns:
            MagicMock: A mock JWKStoreAbstract object.
        """
        store = MagicMock(spec=JWKStoreAbstract)
        store.get_issuer_by_kid = AsyncMock(return_value=OAuth2Issuer("https://example.com"))
        return store

    @pytest.fixture
    def decoder(
        self, jwt_config: JWTBearerAuthenticationConfig, mock_jwks_store: MagicMock
    ) -> GenericJWTBearerTokenDecoder[JWTPayload]:
        """Create a JWT bearer token decoder.

        Args:
            jwt_config (JWTBearerAuthenticationConfig): The JWT config.
            mock_jwks_store (MagicMock): The mock JWKS store.

        Returns:
            GenericJWTBearerTokenDecoder[JWTPayload]: A JWT bearer token decoder.
        """
        decoder_instance = GenericJWTBearerTokenDecoder[JWTPayload](
            jwt_bearer_authentication_config=jwt_config,
            jwks_store=mock_jwks_store,
        )
        # __orig_bases__ resolves to TypeVar at runtime for parameterized generics; set payload model for tests
        decoder_instance._payload_model = JWTPayload

        return decoder_instance

    @pytest.fixture
    def valid_decoded_payload(self) -> dict[str, Any]:
        """Create a valid decoded JWT payload.

        Returns:
            dict[str, Any]: A valid decoded JWT payload.
        """
        now = datetime.datetime.now(tz=datetime.UTC)
        return {
            "scp": "read write",
            "aud": "test_audience",
            "iss": "https://example.com",
            "exp": int(now.timestamp()) + 3600,
            "iat": int(now.timestamp()),
            "nbf": int(now.timestamp()),
            "sub": "test_subject",
        }

    @pytest.mark.asyncio
    async def test_decode_payload_success(
        self,
        decoder: GenericJWTBearerTokenDecoder[JWTPayload],
        jwt_token: JWTToken,
        valid_decoded_payload: dict[str, Any],
        mock_jwks_store: MagicMock,
    ) -> None:
        """Test successful payload decoding.

        Args:
            decoder (GenericJWTBearerTokenDecoder[JWTPayload]): The decoder instance.
            jwt_token (JWTToken): The JWT token.
            valid_decoded_payload (dict[str, Any]): The valid decoded payload.
            mock_jwks_store (MagicMock): The mock JWKS store.
        """
        mock_jwk = MagicMock(spec=PyJWK)
        mock_jwks_store.get_jwk = AsyncMock(return_value=mock_jwk)

        with patch("fastapi_factory_utilities.core.security.jwt.decoders.get_unverified_header") as mock_get_header:
            mock_get_header.return_value = {"kid": "test_kid"}
            with patch("fastapi_factory_utilities.core.security.jwt.decoders.decode_jwt_token_payload") as mock_decode:
                mock_decode.return_value = valid_decoded_payload

                result = await decoder.decode_payload(jwt_token=jwt_token)

                assert isinstance(result, JWTPayload)
                assert result.scp == ["read", "write"]
                assert result.aud == ["test_audience"]
                assert result.iss == "https://example.com"
                assert result.sub == "test_subject"
                mock_get_header.assert_called_once_with(jwt_token)
                mock_jwks_store.get_jwk.assert_called_once_with(kid="test_kid")
                mock_jwks_store.get_issuer_by_kid.assert_called_once_with(kid="test_kid")
                mock_decode.assert_called_once_with(
                    jwt_token=jwt_token,
                    public_key=mock_jwk,
                    jwt_bearer_authentication_config=decoder._jwt_bearer_authentication_config,
                    issuer=OAuth2Issuer("https://example.com"),
                )

    @pytest.mark.asyncio
    async def test_decode_payload_raises_invalid_jwt_error(
        self,
        decoder: GenericJWTBearerTokenDecoder[JWTPayload],
        jwt_token: JWTToken,
        mock_jwks_store: MagicMock,
    ) -> None:
        """Test that InvalidJWTError is raised when decode fails.

        Args:
            decoder (GenericJWTBearerTokenDecoder[JWTPayload]): The decoder instance.
            jwt_token (JWTToken): The JWT token.
            mock_jwks_store (MagicMock): The mock JWKS store.
        """
        mock_jwk = MagicMock(spec=PyJWK)
        mock_jwks_store.get_jwk = AsyncMock(return_value=mock_jwk)

        with patch("fastapi_factory_utilities.core.security.jwt.decoders.get_unverified_header") as mock_get_header:
            mock_get_header.return_value = {"kid": "test_kid"}
            with patch("fastapi_factory_utilities.core.security.jwt.decoders.decode_jwt_token_payload") as mock_decode:
                mock_decode.side_effect = InvalidJWTError("Failed to decode")

                with pytest.raises(InvalidJWTError) as exc_info:
                    await decoder.decode_payload(jwt_token=jwt_token)

                assert "Failed to decode" in str(exc_info.value)

    @pytest.mark.asyncio
    async def test_decode_payload_raises_invalid_jwt_error_on_unknown_kid(
        self,
        decoder: GenericJWTBearerTokenDecoder[JWTPayload],
        jwt_token: JWTToken,
        mock_jwks_store: MagicMock,
    ) -> None:
        """Unknown JWKS kid must map to InvalidJWTError (not leak as KeyError 500)."""
        mock_jwks_store.get_jwk = AsyncMock(side_effect=KeyError("openapi-contract-test"))

        with patch("fastapi_factory_utilities.core.security.jwt.decoders.get_unverified_header") as mock_get_header:
            mock_get_header.return_value = {"kid": "openapi-contract-test"}

            with pytest.raises(InvalidJWTError) as exc_info:
                await decoder.decode_payload(jwt_token=jwt_token)

            assert "Unknown JWT kid" in str(exc_info.value)
            assert "openapi-contract-test" in str(exc_info.value)

    @pytest.mark.asyncio
    async def test_decode_payload_raises_invalid_jwt_payload_error_on_validation_failure(
        self,
        decoder: GenericJWTBearerTokenDecoder[JWTPayload],
        jwt_token: JWTToken,
        mock_jwks_store: MagicMock,
    ) -> None:
        """Test that InvalidJWTPayploadError is raised when payload validation fails.

        Args:
            decoder (GenericJWTBearerTokenDecoder[JWTPayload]): The decoder instance.
            jwt_token (JWTToken): The JWT token.
            mock_jwks_store (MagicMock): The mock JWKS store.
        """
        mock_jwk = MagicMock(spec=PyJWK)
        mock_jwks_store.get_jwk = AsyncMock(return_value=mock_jwk)

        invalid_payload = {"invalid": "payload"}
        with patch("fastapi_factory_utilities.core.security.jwt.decoders.get_unverified_header") as mock_get_header:
            mock_get_header.return_value = {"kid": "test_kid"}
            with patch("fastapi_factory_utilities.core.security.jwt.decoders.decode_jwt_token_payload") as mock_decode:
                mock_decode.return_value = invalid_payload

                with pytest.raises(InvalidJWTPayploadError) as exc_info:
                    await decoder.decode_payload(jwt_token=jwt_token)

                assert "Failed to validate the JWT bearer token payload" in str(exc_info.value)
                assert exc_info.value.__cause__ is not None
                assert isinstance(exc_info.value.__cause__, ValidationError)

    @pytest.mark.asyncio
    async def test_decode_payload_with_missing_required_fields(
        self,
        decoder: GenericJWTBearerTokenDecoder[JWTPayload],
        jwt_token: JWTToken,
        mock_jwks_store: MagicMock,
    ) -> None:
        """Test that InvalidJWTPayploadError is raised when required fields are missing.

        Args:
            decoder (GenericJWTBearerTokenDecoder[JWTPayload]): The decoder instance.
            jwt_token (JWTToken): The JWT token.
            mock_jwks_store (MagicMock): The mock JWKS store.
        """
        mock_jwk = MagicMock(spec=PyJWK)
        mock_jwks_store.get_jwk = AsyncMock(return_value=mock_jwk)

        incomplete_payload = {
            "scp": "read",
            # Missing other required fields
        }
        with patch("fastapi_factory_utilities.core.security.jwt.decoders.get_unverified_header") as mock_get_header:
            mock_get_header.return_value = {"kid": "test_kid"}
            with patch("fastapi_factory_utilities.core.security.jwt.decoders.decode_jwt_token_payload") as mock_decode:
                mock_decode.return_value = incomplete_payload

                with pytest.raises(InvalidJWTPayploadError) as exc_info:
                    await decoder.decode_payload(jwt_token=jwt_token)

                assert "Failed to validate the JWT bearer token payload" in str(exc_info.value)
                assert exc_info.value.__cause__ is not None
                assert isinstance(exc_info.value.__cause__, ValidationError)

    @pytest.mark.asyncio
    async def test_decode_payload_with_invalid_timestamp_format(
        self,
        decoder: GenericJWTBearerTokenDecoder[JWTPayload],
        jwt_token: JWTToken,
        mock_jwks_store: MagicMock,
    ) -> None:
        """Test that InvalidJWTPayploadError is raised when timestamp format is invalid.

        Args:
            decoder (GenericJWTBearerTokenDecoder[JWTPayload]): The decoder instance.
            jwt_token (JWTToken): The JWT token.
            mock_jwks_store (MagicMock): The mock JWKS store.
        """
        mock_jwk = MagicMock(spec=PyJWK)
        mock_jwks_store.get_jwk = AsyncMock(return_value=mock_jwk)

        invalid_timestamp_payload = {
            "scp": "read write",
            "aud": "test_audience",
            "iss": "https://example.com",
            "exp": "invalid_timestamp",
            "iat": "invalid_timestamp",
            "nbf": "invalid_timestamp",
            "sub": "test_subject",
        }
        with patch("fastapi_factory_utilities.core.security.jwt.decoders.get_unverified_header") as mock_get_header:
            mock_get_header.return_value = {"kid": "test_kid"}
            with patch("fastapi_factory_utilities.core.security.jwt.decoders.decode_jwt_token_payload") as mock_decode:
                mock_decode.return_value = invalid_timestamp_payload

                with pytest.raises(InvalidJWTPayploadError) as exc_info:
                    await decoder.decode_payload(jwt_token=jwt_token)

                assert "Failed to validate the JWT bearer token payload" in str(exc_info.value)
                assert exc_info.value.__cause__ is not None
                assert isinstance(exc_info.value.__cause__, ValidationError)

    @pytest.mark.asyncio
    async def test_decode_payload_returns_custom_payload_subtype(
        self,
        jwt_config: JWTBearerAuthenticationConfig,
        mock_jwks_store: MagicMock,
        jwt_token: JWTToken,
        valid_decoded_payload: dict[str, Any],
    ) -> None:
        """Test that GenericJWTBearerTokenDecoder returns the generic payload model (e.g. JWTPayload subclass).

        Args:
            jwt_config (JWTBearerAuthenticationConfig): The JWT config.
            mock_jwks_store (MagicMock): The mock JWKS store.
            jwt_token (JWTToken): The JWT token.
            valid_decoded_payload (dict[str, Any]): The valid decoded payload.
        """

        class CustomJWTPayload(JWTPayload):
            """Minimal subclass of JWTPayload for testing generic decoder."""

            pass

        decoder = GenericJWTBearerTokenDecoder[CustomJWTPayload](
            jwt_bearer_authentication_config=jwt_config,
            jwks_store=mock_jwks_store,
        )
        decoder._payload_model = CustomJWTPayload

        mock_jwk = MagicMock(spec=PyJWK)
        mock_jwks_store.get_jwk = AsyncMock(return_value=mock_jwk)

        with patch("fastapi_factory_utilities.core.security.jwt.decoders.get_unverified_header") as mock_get_header:
            mock_get_header.return_value = {"kid": "test_kid"}
            with patch("fastapi_factory_utilities.core.security.jwt.decoders.decode_jwt_token_payload") as mock_decode:
                mock_decode.return_value = valid_decoded_payload

                result = await decoder.decode_payload(jwt_token=jwt_token)

                assert isinstance(result, CustomJWTPayload)
                assert isinstance(result, JWTPayload)
                assert result.scp == ["read", "write"]
                assert result.sub == "test_subject"
