"""Unit tests for dropping cached introspection results on revocation."""

import asyncio
import datetime
from unittest.mock import AsyncMock

import pytest

from fastapi_factory_utilities.core.security.jwt import (
    invalidate_all_introspect_cache,
    invalidate_introspect_cache,
)
from fastapi_factory_utilities.core.security.jwt import verifiers as verifiers_module
from fastapi_factory_utilities.core.security.jwt.configs import JWTBearerAuthenticationConfig
from fastapi_factory_utilities.core.security.jwt.exceptions import InvalidJWTError
from fastapi_factory_utilities.core.security.jwt.objects import JWTPayload
from fastapi_factory_utilities.core.security.jwt.verifiers import (
    GenericHydraJWTVerifier,
    clear_introspect_cache,
)
from fastapi_factory_utilities.core.security.types import JWTToken
from fastapi_factory_utilities.core.services.hydra.objects import HydraTokenIntrospectObject

ISSUER: str = "https://customer.example.com/"
OTHER_ISSUER: str = "https://internal.example.com/"
TOKEN: JWTToken = JWTToken("test.jwt.token")

Verifier = GenericHydraJWTVerifier[JWTPayload, HydraTokenIntrospectObject]


def _introspection(*, sub: str = "alice", client_id: str = "portal", active: bool = True) -> HydraTokenIntrospectObject:
    """Build an introspection result."""
    return HydraTokenIntrospectObject(
        active=active,
        aud=["api"],
        client_id=client_id,
        exp=1234567890,
        iat=1234567890,
        iss=ISSUER,
        nbf=1234567890,
        scope="openid",
        sub=sub,
        token_type="Bearer",
        token_use="access",
    )


def _payload(*, jti: str, sub: str = "alice") -> JWTPayload:
    """Build a JWT payload valid for one hour."""
    now = datetime.datetime.now(tz=datetime.UTC)
    return JWTPayload(
        scp="openid",
        aud="api",
        iss=ISSUER,
        exp=int((now + datetime.timedelta(hours=1)).timestamp()),
        iat=int(now.timestamp()),
        nbf=int((now - datetime.timedelta(minutes=1)).timestamp()),
        sub=sub,
        jti=jti,
    )


def _config(issuer: str = ISSUER) -> JWTBearerAuthenticationConfig:
    """Build a config with the introspection cache on."""
    return JWTBearerAuthenticationConfig(
        authorized_audiences=["api"],
        issuer=issuer,
        cache_enabled=True,
        cache_ttl_seconds=300,
    )


def _verifier(service: AsyncMock, issuer: str = ISSUER) -> Verifier:
    """Build a caching verifier on a mocked introspection service."""
    return Verifier(hydra_introspect_service=service, config=_config(issuer))


def _service(result: HydraTokenIntrospectObject) -> AsyncMock:
    """Build a mocked introspection service returning ``result``."""
    service = AsyncMock()
    service.introspect.return_value = result
    return service


@pytest.fixture(autouse=True)
def _reset_cache() -> None:
    """Start every test with an empty cache and no markers."""
    clear_introspect_cache()


@pytest.fixture
def issuer() -> str:
    """Return the issuer string as the verifier sees it."""
    return str(_config().issuer)


class TestInvalidateIntrospectCache:
    """Tests for ``invalidate_introspect_cache``."""

    @pytest.mark.asyncio
    async def test_revoked_subject_is_introspected_again(self, issuer: str) -> None:
        """A cached token of the revoked subject is introspected again and refused."""
        service = _service(_introspection(sub="alice"))
        verifier = _verifier(service)
        await verifier.verify(TOKEN, _payload(jti="a1"))
        await verifier.verify(TOKEN, _payload(jti="a1"))
        assert service.introspect.await_count == 1

        removed = invalidate_introspect_cache(issuer=issuer, subject="alice")

        assert removed == 1
        service.introspect.return_value = _introspection(sub="alice", active=False)
        with pytest.raises(InvalidJWTError):
            await verifier.verify(TOKEN, _payload(jti="a1"))
        assert service.introspect.await_count == 2  # noqa: PLR2004

    @pytest.mark.asyncio
    async def test_other_subjects_keep_their_cache(self, issuer: str) -> None:
        """Entries of other subjects stay cached."""
        alice = _service(_introspection(sub="alice"))
        bob = _service(_introspection(sub="bob"))
        await _verifier(alice).verify(TOKEN, _payload(jti="a1"))
        await _verifier(bob).verify(TOKEN, _payload(jti="b1", sub="bob"))

        assert invalidate_introspect_cache(issuer=issuer, subject="alice") == 1

        await _verifier(bob).verify(TOKEN, _payload(jti="b1", sub="bob"))
        assert bob.introspect.await_count == 1

    @pytest.mark.asyncio
    async def test_other_issuer_keeps_its_cache(self, issuer: str) -> None:
        """The same subject under another issuer is not touched."""
        service = _service(_introspection(sub="alice"))
        await _verifier(service, issuer=OTHER_ISSUER).verify(TOKEN, _payload(jti="a1"))

        assert invalidate_introspect_cache(issuer=issuer, subject="alice") == 0

        await _verifier(service, issuer=OTHER_ISSUER).verify(TOKEN, _payload(jti="a1"))
        assert service.introspect.await_count == 1

    @pytest.mark.asyncio
    async def test_subject_and_client_only_drops_that_client(self, issuer: str) -> None:
        """With a client id, only that client's entries of the subject go."""
        portal = _service(_introspection(sub="alice", client_id="portal"))
        app = _service(_introspection(sub="alice", client_id="mobile"))
        await _verifier(portal).verify(TOKEN, _payload(jti="p1"))
        await _verifier(app).verify(TOKEN, _payload(jti="m1"))

        assert invalidate_introspect_cache(issuer=issuer, subject="alice", client_id="mobile") == 1

        await _verifier(portal).verify(TOKEN, _payload(jti="p1"))
        assert portal.introspect.await_count == 1

    @pytest.mark.asyncio
    async def test_client_only_drops_every_subject_of_that_client(self, issuer: str) -> None:
        """An event with a client id and no subject drops all entries of the client."""
        system = _service(_introspection(sub="worker", client_id="worker"))
        other = _service(_introspection(sub="alice", client_id="portal"))
        await _verifier(system).verify(TOKEN, _payload(jti="w1", sub="worker"))
        await _verifier(other).verify(TOKEN, _payload(jti="p1"))

        assert invalidate_introspect_cache(issuer=issuer, client_id="worker") == 1

        await _verifier(other).verify(TOKEN, _payload(jti="p1"))
        assert other.introspect.await_count == 1

    @pytest.mark.asyncio
    async def test_repeated_event_only_reintrospects(self, issuer: str) -> None:
        """The same event twice causes re-introspection; a valid token is still accepted."""
        service = _service(_introspection(sub="alice"))
        verifier = _verifier(service)
        await verifier.verify(TOKEN, _payload(jti="a1"))

        invalidate_introspect_cache(issuer=issuer, subject="alice")
        invalidate_introspect_cache(issuer=issuer, subject="alice")

        await verifier.verify(TOKEN, _payload(jti="a1"))
        await verifier.verify(TOKEN, _payload(jti="a1"))
        assert service.introspect.await_count == 2  # noqa: PLR2004
        assert verifier.introspect_object.sub == "alice"

    def test_needs_subject_or_client(self, issuer: str) -> None:
        """An event naming neither a subject nor a client is refused."""
        with pytest.raises(ValueError, match="subject"):
            invalidate_introspect_cache(issuer=issuer)

    def test_before_any_cache_use(self, issuer: str) -> None:
        """It works before the cache exists and removes nothing."""
        assert invalidate_introspect_cache(issuer=issuer, subject="alice") == 0

    def test_full_marker_store_falls_back_to_clear_all(self, issuer: str, monkeypatch: pytest.MonkeyPatch) -> None:
        """When the marker store is full, everything is cleared instead of evicting a marker."""
        monkeypatch.setattr(verifiers_module, "REVOCATION_MARKER_MAX_ENTRIES", 2)
        invalidate_introspect_cache(issuer=issuer, subject="a")
        invalidate_introspect_cache(issuer=issuer, subject="b")

        assert invalidate_introspect_cache(issuer=issuer, subject="c") == 0
        assert verifiers_module._CLEAR_ALL_MARKER is not None  # pyright: ignore[reportPrivateUsage]


class TestInFlightIntrospection:
    """An introspection that straddles the revocation is not cached."""

    @staticmethod
    def _slow_service(result: HydraTokenIntrospectObject, started: asyncio.Event, release: asyncio.Event) -> AsyncMock:
        """Build a service whose introspection waits for ``release``."""

        async def introspect(**_kwargs: object) -> HydraTokenIntrospectObject:
            started.set()
            await release.wait()
            return result

        service = AsyncMock()
        service.introspect.side_effect = introspect
        return service

    @pytest.mark.asyncio
    async def test_result_fetched_before_revoke_is_not_cached(self, issuer: str) -> None:
        """A result that was in flight when the event arrived is used once, not cached."""
        started, release = asyncio.Event(), asyncio.Event()
        service = self._slow_service(_introspection(sub="alice"), started, release)
        verifier = _verifier(service)

        task = asyncio.create_task(verifier.verify(TOKEN, _payload(jti="a1")))
        await started.wait()
        invalidate_introspect_cache(issuer=issuer, subject="alice")
        release.set()
        await task

        await verifier.verify(TOKEN, _payload(jti="a1"))
        assert service.introspect.await_count == 2  # noqa: PLR2004

    @pytest.mark.asyncio
    async def test_unrelated_in_flight_result_is_cached(self, issuer: str) -> None:
        """An in-flight result of another subject is still cached."""
        started, release = asyncio.Event(), asyncio.Event()
        service = self._slow_service(_introspection(sub="bob"), started, release)
        verifier = _verifier(service)

        task = asyncio.create_task(verifier.verify(TOKEN, _payload(jti="b1", sub="bob")))
        await started.wait()
        invalidate_introspect_cache(issuer=issuer, subject="alice")
        release.set()
        await task

        await verifier.verify(TOKEN, _payload(jti="b1", sub="bob"))
        assert service.introspect.await_count == 1

    @pytest.mark.asyncio
    async def test_introspection_started_after_revoke_is_cached(self, issuer: str) -> None:
        """A result fetched after the event is cached again as usual."""
        invalidate_introspect_cache(issuer=issuer, subject="alice")
        service = _service(_introspection(sub="alice"))
        verifier = _verifier(service)

        await verifier.verify(TOKEN, _payload(jti="a2"))
        await verifier.verify(TOKEN, _payload(jti="a2"))
        assert service.introspect.await_count == 1


class TestInvalidateAll:
    """Tests for ``invalidate_all_introspect_cache``."""

    @pytest.mark.asyncio
    async def test_clears_every_entry(self) -> None:
        """Every subject is introspected again after a clear-all."""
        alice = _service(_introspection(sub="alice"))
        bob = _service(_introspection(sub="bob"))
        await _verifier(alice).verify(TOKEN, _payload(jti="a1"))
        await _verifier(bob).verify(TOKEN, _payload(jti="b1", sub="bob"))

        invalidate_all_introspect_cache()

        await _verifier(alice).verify(TOKEN, _payload(jti="a1"))
        await _verifier(bob).verify(TOKEN, _payload(jti="b1", sub="bob"))
        assert alice.introspect.await_count == 2  # noqa: PLR2004
        assert bob.introspect.await_count == 2  # noqa: PLR2004

    @pytest.mark.asyncio
    async def test_blocks_in_flight_write(self) -> None:
        """A result in flight during the clear-all is not cached."""
        started, release = asyncio.Event(), asyncio.Event()
        service = TestInFlightIntrospection._slow_service(  # pyright: ignore[reportPrivateUsage]
            _introspection(sub="bob"), started, release
        )
        verifier = _verifier(service)

        task = asyncio.create_task(verifier.verify(TOKEN, _payload(jti="b1", sub="bob")))
        await started.wait()
        invalidate_all_introspect_cache()
        release.set()
        await task

        await verifier.verify(TOKEN, _payload(jti="b1", sub="bob"))
        assert service.introspect.await_count == 2  # noqa: PLR2004

    @pytest.mark.asyncio
    async def test_without_events_behaviour_is_unchanged(self) -> None:
        """With no event, the second verify is served from the cache."""
        service = _service(_introspection(sub="alice"))
        verifier = _verifier(service)
        await verifier.verify(TOKEN, _payload(jti="a1"))
        await verifier.verify(TOKEN, _payload(jti="a1"))
        assert service.introspect.await_count == 1
