"""Deco nodes as the app lists them over TPAP (opcode ``0x400F``, ``DEVICE_LIST_GET``)."""

from __future__ import annotations

from dataclasses import dataclass

from .._json import JsonObject, get_str
from ._utils import decode_b64, normalize_mac

_CUSTOM_NICKNAME: str = "custom"


@dataclass(frozen=True)
class AppNode:
    """One Deco of the mesh; ``device_id`` is what clients' ``device_id`` and link priority use.

    ``nickname`` is the preset location name (``"office"``, ``"basement"``, …)
    or, when the owner typed one, the decoded ``custom_nickname``.
    """

    device_id: str
    mac: str
    nickname: str
    role: str
    device_model: str = ""
    ip: str = ""

    @classmethod
    def from_api(cls, data: JsonObject) -> AppNode:
        """Build ``AppNode`` from one entry of the reply's ``device_list``."""
        nickname = get_str(data, "nickname")
        custom = get_str(data, "custom_nickname")
        if custom and nickname in {_CUSTOM_NICKNAME, ""}:
            nickname = decode_b64(custom)
        return cls(
            device_id=get_str(data, "device_id"),
            mac=normalize_mac(get_str(data, "mac")),
            nickname=nickname,
            role=get_str(data, "role"),
            device_model=get_str(data, "device_model"),
            ip=get_str(data, "ip"),
        )
