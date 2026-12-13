"""Provides security-related functions for the API."""

from .configs import (
    DependsJWTBearerAuthenticationConfig,
    JWTBearerAuthenticationConfig,
    JWTBearerAuthenticationConfigBuilder,
    JWTLocation,
)
from .decoders import GenericJWTBearerTokenDecoder, JWTBearerTokenDecoderAbstract, decode_jwt_token_payload
from .exceptions import (
    ExpiredJWTError,
    HydraJWKSStoreError,
    InvalidJWTError,
    InvalidJWTPayploadError,
    JWTAuthenticationError,
    JWTBearerAuthenticationConfigBuilderError,
    MissingJWTCredentialsError,
    NotVerifiedJWTError,
)
from .objects import JWTPayload
from .services import JWTAuthenticationServiceAbstract
from .stores import (
    DependsHydraJWKStoreMemory,
    JWKStoreAbstract,
    JWKStoreMemory,
    configure_jwks_in_memory_store_from_hydra_introspect_services,
)
from .verifiers import (
    GenericHydraJWTVerifier,
    JWTNoOpIntrospectionVerifier,
    JWTVerifierAbstract,
    invalidate_all_introspect_cache,
    invalidate_introspect_cache,
)
from .verifiers import JWTNoneVerifier as JWTNoneVerifier  # re-export; omitted from __all__

__all__: list[str] = [
    "DependsHydraJWKStoreMemory",
    "DependsJWTBearerAuthenticationConfig",
    "ExpiredJWTError",
    "GenericHydraJWTVerifier",
    "GenericJWTBearerTokenDecoder",
    "HydraJWKSStoreError",
    "InvalidJWTError",
    "InvalidJWTPayploadError",
    "JWKStoreAbstract",
    "JWKStoreMemory",
    "JWTAuthenticationError",
    "JWTAuthenticationServiceAbstract",
    "JWTBearerAuthenticationConfig",
    "JWTBearerAuthenticationConfigBuilder",
    "JWTBearerAuthenticationConfigBuilderError",
    "JWTBearerTokenDecoderAbstract",
    "JWTLocation",
    "JWTNoOpIntrospectionVerifier",
    "JWTPayload",
    "JWTVerifierAbstract",
    "MissingJWTCredentialsError",
    "NotVerifiedJWTError",
    "configure_jwks_in_memory_store_from_hydra_introspect_services",
    "decode_jwt_token_payload",
    "invalidate_all_introspect_cache",
    "invalidate_introspect_cache",
]
