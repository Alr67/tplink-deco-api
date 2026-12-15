"""Clients, nodes and per-client link priority over TPAP, as the Deco app's client screens do.

Pinning a client mirrors ``ClientLinkPriorityActivity.b2`` →
``viewmodel.d2.u`` → ``repository.q0.g2``: the client's full ``ClientBean``
from ``CLIENT_LIST_GET`` is sent back on ``CLIENT_LIST_SET`` with only its
``link_priority`` replaced, inside ``ClientSetParams`` (``{"client_list":
[bean]}``) and the usual ``{"params": ..., "config_version": <epoch ms>}``
``AppRequest`` wrapper. See :mod:`._client_bean` for the bean serialisation.
"""

from __future__ import annotations

import logging
import time
from collections.abc import Mapping
from typing import TYPE_CHECKING, Literal

from .._json import get_str
from ..models import AppClient, AppNode
from ..models._utils import normalize_mac
from ._client_bean import build_link_priority, serialize_client
from ._request import require_mac

if TYPE_CHECKING:
    from collections.abc import Callable

    from .._json import JsonObject, JsonValue
    from ._request import OpcodeRequestSender

log: logging.Logger = logging.getLogger("tplink_deco_api.app_clients")

OPCODE_DEVICE_LIST_GET: int = 0x400F
OPCODE_CLIENT_LIST_GET: int = 0x4012
OPCODE_CLIENT_LIST_SET: int = 0x4013

type LinkPriorityBand = Literal["band2_4", "band5", "band6"]

LINK_PRIORITY_BANDS: tuple[LinkPriorityBand, ...] = ("band2_4", "band5", "band6")


class AppClientService:
    """Lists clients and nodes and pins a client to a node and/or band."""

    def __init__(self, send: OpcodeRequestSender, clock: Callable[[], float] = time.time) -> None:
        self._send = send
        self._clock = clock

    def get_clients(self) -> list[AppClient]:
        """Return every known client with its serving node, signal per band and link priority."""
        return [AppClient.from_api(item) for item in self._read_clients()]

    def get_nodes(self) -> list[AppNode]:
        """Return every Deco of the mesh with the ``device_id`` clients refer to."""
        result = self._send(OPCODE_DEVICE_LIST_GET, None)
        return [AppNode.from_api(item) for item in _objects(result, "device_list")]

    def set_link_priority(
        self,
        mac: str,
        *,
        device_id: str | None = None,
        band: LinkPriorityBand | None = None,
    ) -> None:
        """Pin client ``mac`` to node ``device_id`` and/or ``band``; ``None`` means automatic.

        Both are validated against a fresh read of the client and node lists
        before anything is sent. Passing neither returns the client to fully
        automatic steering. The router may briefly disconnect the client.
        """
        target = normalize_mac(require_mac(mac))
        if band is not None and band not in LINK_PRIORITY_BANDS:
            message = (
                f"Failed to set link priority: band {band!r} is not one of {LINK_PRIORITY_BANDS}"
            )
            raise ValueError(message)
        client = self._find_client(target)
        if device_id is not None:
            known = {node.device_id for node in self.get_nodes()}
            if device_id not in known:
                message = f"Failed to set link priority: {device_id!r} is not a node of this mesh"
                raise ValueError(message)
        link_priority = build_link_priority(device_id=device_id, band=band)
        log.debug("Setting link priority of %s: %s", target, link_priority)
        request: dict[str, JsonValue] = {
            "params": {"client_list": [serialize_client(client, link_priority)]},
            "config_version": int(self._clock() * 1000),
        }
        self._send(OPCODE_CLIENT_LIST_SET, request)

    def _read_clients(self) -> list[JsonObject]:
        return _objects(self._send(OPCODE_CLIENT_LIST_GET, None), "client_list")

    def _find_client(self, mac: str) -> JsonObject:
        for item in self._read_clients():
            if normalize_mac(get_str(item, "mac")) == mac:
                return item
        message = f"Failed to set link priority: no client {mac} in the client list"
        raise ValueError(message)


def _objects(result: JsonObject, key: str) -> list[JsonObject]:
    items = result.get(key)
    if not isinstance(items, (list, tuple)):
        return []
    return [item for item in items if isinstance(item, Mapping)]
