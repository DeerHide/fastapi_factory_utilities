"""Provides the JWT bearer token validator."""

import warnings
from abc import ABC, abstractmethod
from datetime import UTC, datetime
from time import monotonic, perf_counter
from typing import Any, Generic, TypeVar, cast

from cacheout import Cache  # type: ignore[attr-defined]
from opentelemetry.trace import Span, SpanKind, Status, StatusCode

from fastapi_factory_utilities.core.security.types import JWTToken
from fastapi_factory_utilities.core.services.hydra import (
    HydraAccessToken,
    HydraIntrospectGenericService,
    HydraOperationError,
    HydraTokenIntrospectObject,
)

from .configs import JWTBearerAuthenticationConfig
from .exceptions import InvalidJWTError
from .objects import JWTPayload
from .telemetry import (
    ATTR_OUTCOME,
    JWT_VERIFY_DURATION,
    OUTCOME_EXPIRED,
    OUTCOME_INVALID_JWT,
    OUTCOME_NOT_VERIFIED,
    OUTCOME_SUCCESS,
    TRACER,
    get_identifier_attributes,
)

JWTBearerPayloadGeneric = TypeVar("JWTBearerPayloadGeneric", bound=JWTPayload)
HydraIntrospectObjectGeneric = TypeVar("HydraIntrospectObjectGeneric", bound=HydraTokenIntrospectObject)

# ponytail: single shared Cache, maxsize fixed at first enabled verify(); upgrade path is per-issuer caches.
_INTROSPECT_CACHE: Cache | None = None


def _get_introspect_cache(maxsize: int) -> Cache:
    """Return the module-level introspection cache, creating it on first use.

    Args:
        maxsize: Maximum number of entries the cache may hold.

    Returns:
        Cache: The shared introspection cache instance.
    """
    global _INTROSPECT_CACHE  # noqa: PLW0603
    if _INTROSPECT_CACHE is None:
        _INTROSPECT_CACHE = Cache(maxsize=maxsize)
    return _INTROSPECT_CACHE


def clear_introspect_cache() -> None:
    """Clear the module-level introspection cache and revocation markers (for tests)."""
    global _INTROSPECT_CACHE, _REVOCATION_MARKERS, _CLEAR_ALL_MARKER  # noqa: PLW0603
    if _INTROSPECT_CACHE is not None:
        _INTROSPECT_CACHE.clear()
    _INTROSPECT_CACHE = None
    _REVOCATION_MARKERS = None
    _CLEAR_ALL_MARKER = None


# Revocation markers: (issuer, subject | None, client_id | None) -> local monotonic receipt time.
# A marker stops an introspection that started before it from being written to the cache, which
# closes the race where a result fetched just before a revoke is stored just after the purge.
# Monotonic local time is used on purpose: the event's own timestamp comes from another clock,
# and receipt always follows the revoke in Hydra.
_RevocationMarkerKey = tuple[str, str | None, str | None]
_REVOCATION_MARKERS: Cache | None = None
_CLEAR_ALL_MARKER: float | None = None
REVOCATION_MARKER_MAX_ENTRIES: int = 10000
DEFAULT_REVOCATION_MARKER_TTL_SECONDS: int = 600


def _get_revocation_markers() -> Cache:
    """Return the module-level revocation marker store, creating it on first use."""
    global _REVOCATION_MARKERS  # noqa: PLW0603
    if _REVOCATION_MARKERS is None:
        _REVOCATION_MARKERS = Cache(maxsize=REVOCATION_MARKER_MAX_ENTRIES)
    return _REVOCATION_MARKERS


def invalidate_all_introspect_cache() -> None:
    """Drop every cached introspection result and block in-flight writes.

    Use it when revocation events may have been missed, for example when the
    connection to the event bus comes back after a drop. An introspection that
    started before this call is not written to the cache.
    """
    global _CLEAR_ALL_MARKER, _REVOCATION_MARKERS  # noqa: PLW0603
    _CLEAR_ALL_MARKER = monotonic()
    if _INTROSPECT_CACHE is not None:
        _INTROSPECT_CACHE.clear()
    # Every marker is older than the clear-all marker, so none is needed any more.
    _REVOCATION_MARKERS = None


def invalidate_introspect_cache(
    *,
    issuer: str,
    subject: str | None = None,
    client_id: str | None = None,
    marker_ttl_seconds: int = DEFAULT_REVOCATION_MARKER_TTL_SECONDS,
) -> int:
    """Drop the cached introspection results of a revoked subject or client.

    Removes every entry of ``issuer`` whose ``sub`` equals ``subject`` (when
    given) and whose ``client_id`` equals ``client_id`` (when given), and keeps
    a marker so that an introspection already in flight is not cached
    afterwards. Calling it twice is harmless: it only causes re-introspection.

    Args:
        issuer: The configured issuer of the verifier, as ``str(config.issuer)``.
        subject: The revoked subject (identity id), or ``None`` for every subject.
        client_id: The revoked client id, or ``None`` for every client.
        marker_ttl_seconds: How long the in-flight marker is kept. It must be
            longer than an introspection call can take.

    Returns:
        int: The number of cached entries removed.

    Raises:
        ValueError: If neither ``subject`` nor ``client_id`` is given.
    """
    if subject is None and client_id is None:
        raise ValueError("invalidate_introspect_cache needs a subject, a client id or both.")
    markers: Cache = _get_revocation_markers()
    if len(markers) >= REVOCATION_MARKER_MAX_ENTRIES:
        # Never evict a marker silently: fall back to the coarse but safe clear-all.
        invalidate_all_introspect_cache()
        return 0
    marker_key: _RevocationMarkerKey = (issuer, subject, client_id)
    markers.set(marker_key, monotonic(), ttl=marker_ttl_seconds)

    if _INTROSPECT_CACHE is None:
        return 0
    prefix: str = f"{issuer}\0"
    removed: int = 0
    for key in list(_INTROSPECT_CACHE.keys()):
        if not isinstance(key, str) or not key.startswith(prefix):
            continue
        entry: Any = _INTROSPECT_CACHE.get(key)
        if entry is None:
            continue
        if subject is not None and getattr(entry, "sub", None) != subject:
            continue
        if client_id is not None and getattr(entry, "client_id", None) != client_id:
            continue
        _INTROSPECT_CACHE.delete(key)
        removed += 1
    return removed


def _is_cache_write_allowed(*, issuer: str, introspect_object: HydraTokenIntrospectObject, started_at: float) -> bool:
    """Tell whether an introspection result that started at ``started_at`` may be cached.

    Args:
        issuer: The configured issuer of the verifier.
        introspect_object: The introspection result.
        started_at: Local monotonic time at which the introspection call started.

    Returns:
        bool: ``False`` when a revocation marker at or after ``started_at`` matches the result.
    """
    if _CLEAR_ALL_MARKER is not None and _CLEAR_ALL_MARKER >= started_at:
        return False
    if _REVOCATION_MARKERS is None:
        return True
    subject: str = introspect_object.sub
    client_id: str = introspect_object.client_id
    candidate_keys: tuple[_RevocationMarkerKey, ...] = (
        (issuer, subject, None),
        (issuer, subject, client_id),
        (issuer, None, client_id),
    )
    for marker_key in candidate_keys:
        marked_at: float | None = _REVOCATION_MARKERS.get(marker_key)
        if marked_at is not None and marked_at >= started_at:
            return False
    return True


def build_introspect_cache_key(*, issuer: str, jti: str) -> str:
    """Build a namespaced introspection cache key.

    Keys must never be ``jti`` alone: the process-global cache is shared across
    verifiers/issuers, so collisions would reuse another tenant's introspection.

    Args:
        issuer: Configured token issuer (namespace).
        jti: JWT ID claim.

    Returns:
        str: Cache key scoped to the issuer.
    """
    return f"{issuer}\0{jti}"


def _compute_introspect_cache_ttl_seconds(
    jwt_payload: JWTPayload,
    cache_ttl_seconds: int,
) -> int:
    """Compute the TTL for a cached introspection result.

    Args:
        jwt_payload: The verified JWT payload.
        cache_ttl_seconds: Configured cache TTL in seconds.

    Returns:
        int: Effective cache TTL in seconds, capped by token expiration.
    """
    remaining_seconds: float = (jwt_payload.exp - datetime.now(tz=UTC)).total_seconds()
    return max(1, min(cache_ttl_seconds, int(remaining_seconds)))


class JWTVerifierAbstract(ABC, Generic[JWTBearerPayloadGeneric]):
    """JWT verifier."""

    @abstractmethod
    async def verify(
        self,
        jwt_token: JWTToken,
        jwt_payload: JWTBearerPayloadGeneric,
    ) -> None:
        """Verify the JWT bearer token.

        Args:
            jwt_token (JWTToken): The JWT bearer token.
            jwt_payload (JWTBearerPayloadGeneric): The JWT bearer payload.

        Raises:
            NotVerifiedJWTError: If the JWT bearer token is not verified.
        """
        raise NotImplementedError()


class GenericHydraJWTVerifier(
    JWTVerifierAbstract[JWTBearerPayloadGeneric], Generic[JWTBearerPayloadGeneric, HydraIntrospectObjectGeneric]
):
    """Generic Hydra JWT verifier."""

    def __init__(
        self,
        hydra_introspect_service: HydraIntrospectGenericService[HydraIntrospectObjectGeneric],
        config: JWTBearerAuthenticationConfig | None = None,
    ) -> None:
        """Initialize the Generic Hydra JWT verifier."""
        self._hydra_introspect_service: HydraIntrospectGenericService[HydraIntrospectObjectGeneric] = (
            hydra_introspect_service
        )
        self._config: JWTBearerAuthenticationConfig | None = config
        self._introspect_object: HydraIntrospectObjectGeneric | None = None

    @property
    def introspect_object(self) -> HydraIntrospectObjectGeneric:
        """Get the introspect object.

        Returns:
            HydraTokenIntrospectObject: The introspect object.
        """
        assert self._introspect_object is not None
        return self._introspect_object

    def _record_verify_success(
        self,
        *,
        span: Span,
        start_ts: float,
        identifier_attributes: dict[str, str],
    ) -> None:
        """Record telemetry for a successful JWT verification."""
        span.set_attribute(ATTR_OUTCOME, OUTCOME_SUCCESS)
        span.set_status(Status(StatusCode.OK))
        JWT_VERIFY_DURATION.record(
            amount=perf_counter() - start_ts,
            attributes={ATTR_OUTCOME: OUTCOME_SUCCESS, **identifier_attributes},
        )

    async def verify(self, jwt_token: JWTToken, jwt_payload: JWTBearerPayloadGeneric) -> None:
        """Verify the JWT token.

        Emits the ``jwt.verify`` span and records ``jwt.verify.duration``.

        Args:
            jwt_token: The JWT token.
            jwt_payload: The JWT payload.
        """
        identifier_attributes: dict[str, str] = get_identifier_attributes()
        start_ts: float = perf_counter()
        with TRACER.start_as_current_span(
            name="jwt.verify", kind=SpanKind.INTERNAL, attributes=identifier_attributes
        ) as span:
            cache_key: str | None = None
            if self._config is not None and self._config.cache_enabled and jwt_payload.jti is not None:
                cache_key = build_introspect_cache_key(
                    issuer=str(self._config.issuer),
                    jti=jwt_payload.jti,
                )
                cached_introspect_object: HydraIntrospectObjectGeneric | None = _get_introspect_cache(
                    maxsize=self._config.cache_max_entries
                ).get(cache_key)
                if cached_introspect_object is not None:
                    # Re-check lifetime on hit: TTL may still leave a briefly stale entry.
                    # Inactive results are never written to the cache, so no active re-check.
                    if jwt_payload.exp <= datetime.now(tz=UTC):
                        outcome = OUTCOME_EXPIRED
                        span.set_attribute(ATTR_OUTCOME, outcome)
                        span.set_status(Status(StatusCode.ERROR, "JWT token is expired"))
                        JWT_VERIFY_DURATION.record(
                            amount=perf_counter() - start_ts,
                            attributes={ATTR_OUTCOME: outcome, **identifier_attributes},
                        )
                        raise InvalidJWTError("JWT token is expired")
                    self._introspect_object = cached_introspect_object
                    self._record_verify_success(
                        span=span,
                        start_ts=start_ts,
                        identifier_attributes=identifier_attributes,
                    )
                    return

            introspect_started_at: float = monotonic()
            try:
                self._introspect_object = await self._hydra_introspect_service.introspect(
                    token=cast(HydraAccessToken, jwt_token)
                )
            except HydraOperationError as e:
                outcome = OUTCOME_INVALID_JWT
                span.set_attribute(ATTR_OUTCOME, outcome)
                span.record_exception(e)
                span.set_status(Status(StatusCode.ERROR, str(e)))
                JWT_VERIFY_DURATION.record(
                    amount=perf_counter() - start_ts,
                    attributes={ATTR_OUTCOME: outcome, **identifier_attributes},
                )
                raise InvalidJWTError("Failed to introspect the JWT token") from e

            if self._introspect_object.active is False:
                outcome = OUTCOME_NOT_VERIFIED
                span.set_attribute(ATTR_OUTCOME, outcome)
                span.set_status(Status(StatusCode.ERROR, "JWT token is not active"))
                JWT_VERIFY_DURATION.record(
                    amount=perf_counter() - start_ts,
                    attributes={ATTR_OUTCOME: outcome, **identifier_attributes},
                )
                raise InvalidJWTError("JWT token is not active")

            if (
                cache_key is not None
                and self._config is not None
                and _is_cache_write_allowed(
                    issuer=str(self._config.issuer),
                    introspect_object=self._introspect_object,
                    started_at=introspect_started_at,
                )
            ):
                _get_introspect_cache(maxsize=self._config.cache_max_entries).set(
                    cache_key,
                    self._introspect_object,
                    ttl=_compute_introspect_cache_ttl_seconds(
                        jwt_payload=jwt_payload,
                        cache_ttl_seconds=self._config.cache_ttl_seconds,
                    ),
                )

            self._record_verify_success(
                span=span,
                start_ts=start_ts,
                identifier_attributes=identifier_attributes,
            )


class JWTNoOpIntrospectionVerifier(JWTVerifierAbstract[JWTPayload]):
    """No-op JWT verifier for tests only — skips Hydra introspection/revocation.

    .. warning::
        **Not for production.** After signature decode, tokens are accepted until
        expiry with no server-side ``active`` / revocation check. Prefer
        ``GenericHydraJWTVerifier`` (or equivalent) in real services.

    Instantiation emits a :class:`UserWarning`. The historical name
    ``JWTNoneVerifier`` remains as a compatibility alias.
    """

    def __init__(self) -> None:
        """Warn that this verifier skips introspection."""
        warnings.warn(
            "JWTNoOpIntrospectionVerifier (aka JWTNoneVerifier) skips Hydra "
            "introspection/revocation and is intended for tests only",
            UserWarning,
            stacklevel=2,
        )

    async def verify(self, jwt_token: JWTToken, jwt_payload: JWTPayload) -> None:
        """Accept the token without introspection (test helper).

        Args:
            jwt_token: The JWT bearer token.
            jwt_payload: The JWT bearer payload.
        """
        return


# Compatibility alias — prefer JWTNoOpIntrospectionVerifier in new code.
JWTNoneVerifier = JWTNoOpIntrospectionVerifier
