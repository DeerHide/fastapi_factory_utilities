"""Unit tests for the aiopika Queue resource."""

from unittest.mock import AsyncMock, MagicMock

import pytest
from aio_pika import ExchangeType

from fastapi_factory_utilities.core.plugins.aiopika_plugin import (
    Exchange,
    ExchangeName,
    Queue,
    QueueName,
    RoutingKey,
)


def _connected_queue(**kwargs: object) -> tuple[Queue, MagicMock, MagicMock]:
    """Build a queue on a mocked connection.

    Returns:
        The queue, the mocked channel and the mocked declared queue.
    """
    channel = MagicMock(is_closed=False)
    declared_queue = MagicMock()
    channel.declare_exchange = AsyncMock(return_value=MagicMock())
    channel.declare_queue = AsyncMock(return_value=declared_queue)
    declared_queue.bind = AsyncMock()
    connection = MagicMock()
    connection.channel = AsyncMock(return_value=channel)

    exchange = Exchange(name=ExchangeName("events"), exchange_type=ExchangeType.TOPIC)
    queue = Queue(name=QueueName("revocation-queue"), exchange=exchange, routing_key=RoutingKey("audit.*"), **kwargs)  # type: ignore[arg-type]
    queue.set_robust_connection(connection)
    exchange.set_robust_connection(connection)
    return queue, channel, declared_queue


class TestQueueBindings:
    """Tests for the routing keys a queue is bound with."""

    @pytest.mark.asyncio
    async def test_single_routing_key_by_default(self) -> None:
        """Without extra keys the queue is bound once."""
        queue, _, declared_queue = _connected_queue()

        await queue.setup()

        assert [call.kwargs["routing_key"] for call in declared_queue.bind.await_args_list] == ["audit.*"]

    @pytest.mark.asyncio
    async def test_additional_routing_keys_are_all_bound(self) -> None:
        """Every additional routing key gets its own binding on the same exchange."""
        queue, _, declared_queue = _connected_queue(
            additional_routing_keys=[RoutingKey("security.*"), RoutingKey("iam.revoked")],
        )

        await queue.setup()

        bound = [call.kwargs["routing_key"] for call in declared_queue.bind.await_args_list]
        assert bound == ["audit.*", "security.*", "iam.revoked"]

    @pytest.mark.asyncio
    async def test_transient_exclusive_queue_declaration(self) -> None:
        """A per-process queue can be declared non-durable and auto-delete."""
        queue, channel, _ = _connected_queue(durable=False, auto_delete=True, exclusive=True)

        await queue.setup()

        kwargs = channel.declare_queue.await_args.kwargs
        assert (kwargs["durable"], kwargs["auto_delete"], kwargs["exclusive"]) == (False, True, True)
