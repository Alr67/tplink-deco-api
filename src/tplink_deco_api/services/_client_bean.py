"""Re-serialise a ``CLIENT_LIST_GET`` entry the way the Deco app's Gson ``ClientBean`` does.

The app's link-priority screen (``ClientLinkPriorityActivity.b2``) sets a new
``LinkPriorityBean`` on the ``ClientBean`` it parsed from ``0x4012`` and sends
that bean back on ``0x4013``. Gson only writes the fields the bean declares, so
keys the router sends but the app does not model (``access_host``,
``wire_type``, …) are dropped; primitive fields are always written (``0`` /
``false`` when absent); ``null`` fields are skipped; numeric strings become
numbers; base64 names are decoded and re-encoded; connection types the app's
enum does not know (the firmware's ``"UNKNOWN"``) become ``null``.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from typing import TYPE_CHECKING, Literal

from .._json import get_optional_int
from ..models._utils import decode_b64, encode_b64

if TYPE_CHECKING:
    from .._json import JsonObject, JsonPrimitive, JsonValue

type _Kind = Literal["str", "b64", "int", "bool", "strings", "bands", "object"]

_APP_CONNECTION_TYPES: frozenset[str] = frozenset(
    {
        "band2_4",
        "band5",
        "band6",
        "band6_2",
        "wired",
        "zigbee",
        "bluetooth",
        "band5_1",
        "band5_2",
        "plc",
        "band2+band5",
        "band2+band6",
        "band5+band6",
        "band2+band5+band6",
    }
)


@dataclass(frozen=True)
class _BeanField:
    """One serialised field of an app bean; ``default`` is written when a primitive is absent."""

    key: str
    kind: _Kind
    default: JsonPrimitive = None
    nested: tuple[_BeanField, ...] = ()


def _ints(*keys: str) -> tuple[_BeanField, ...]:
    return tuple(_BeanField(key, "int", 0) for key in keys)


_SIGNAL_BEAN: tuple[_BeanField, ...] = _ints(
    "band2+band5+band6",
    "band2+band5",
    "band2+band6",
    "band2_4",
    "band5+band6",
    "band5",
    "band5_1",
    "band5_2",
    "band6",
    "band6_2",
)
_SPEED_LIMIT_BEAN: tuple[_BeanField, ...] = (
    _BeanField("is_custom", "bool", default=False),
    _BeanField("speed", "int", 0),
)
_SPEED_LIMIT_INFO_BEAN: tuple[_BeanField, ...] = (
    _BeanField("download", "object", nested=_SPEED_LIMIT_BEAN),
    _BeanField("enable", "bool", default=False),
    _BeanField("upload", "object", nested=_SPEED_LIMIT_BEAN),
)
_LINKED_DEVICE_BEAN: tuple[_BeanField, ...] = (
    _BeanField("connection_type", "bands"),
    _BeanField("device_id", "str"),
    _BeanField("rx_rate_list", "object", nested=_SIGNAL_BEAN),
    _BeanField("signal_level", "object", nested=_SIGNAL_BEAN),
    _BeanField("signal_strength", "object", nested=_SIGNAL_BEAN),
    _BeanField("tx_rate_list", "object", nested=_SIGNAL_BEAN),
    _BeanField("bandwidth", "str"),
    _BeanField("encryption_mode", "str"),
    _BeanField("mimo", "int"),
    _BeanField("wireless_ver", "str"),
)
_CLIENT_BEAN: tuple[_BeanField, ...] = (
    _BeanField("access_time", "int"),
    _BeanField("brand", "str"),
    _BeanField("client_mesh", "bool"),
    _BeanField("client_type", "str"),
    _BeanField("custom_client_type", "str"),
    _BeanField("default_name", "b64"),
    _BeanField("enable_isolation", "bool"),
    _BeanField("enable_priority", "bool", default=False),
    _BeanField("extra_realtime_status", "strings"),
    _BeanField("first_connected", "bool"),
    _BeanField("has_set_client_type", "bool"),
    _BeanField("interface", "str"),
    _BeanField("ip", "str"),
    _BeanField("last_online_time", "int"),
    _BeanField("link_priority", "object"),
    _BeanField("linked_device_info", "object", nested=_LINKED_DEVICE_BEAN),
    _BeanField("mac", "str"),
    _BeanField("model", "str"),
    _BeanField("name", "b64"),
    _BeanField("online", "bool"),
    _BeanField("online_time", "int"),
    _BeanField("owner_id", "str"),
    _BeanField("remain_time", "int", 0),
    _BeanField("space_id", "str", ""),
    _BeanField("speed_limit", "object", nested=_SPEED_LIMIT_INFO_BEAN),
    _BeanField("system_version", "str"),
    _BeanField("time_period", "int"),
    _BeanField("user_set_name_type", "bool", default=False),
)


def build_link_priority(*, device_id: str | None, band: str | None) -> dict[str, JsonValue]:
    """Return the ``LinkPriorityBean`` ``ClientLinkPriorityActivity.W1`` builds; ``None`` = auto."""
    fields: tuple[tuple[str, JsonValue], ...] = (
        ("band", None if band is None else [band]),
        ("band_auto", band is None),
        ("device_auto", device_id is None),
        ("device_id", device_id),
    )
    return {key: value for key, value in fields if value is not None}


def serialize_client(
    client: JsonObject, link_priority: Mapping[str, JsonValue]
) -> dict[str, JsonValue]:
    """Return ``client`` as the app's ``ClientBean`` JSON, with ``link_priority`` replaced."""
    bean = _project(client, _CLIENT_BEAN)
    bean["link_priority"] = dict(link_priority)
    return bean


def _project(data: JsonObject, spec: tuple[_BeanField, ...]) -> dict[str, JsonValue]:
    projected: dict[str, JsonValue] = {}
    for bean_field in spec:
        value = _convert(bean_field, data.get(bean_field.key))
        if value is None:
            value = bean_field.default
        if value is not None:
            projected[bean_field.key] = value
    return projected


def _convert(bean_field: _BeanField, value: JsonValue) -> JsonValue:  # noqa: PLR0911 - one branch per Gson type adapter
    if value is None:
        return None
    match bean_field.kind:
        case "object":
            if not isinstance(value, Mapping):
                return None
            return _project(value, bean_field.nested) if bean_field.nested else dict(value)
        case "str":
            return _as_str(value)
        case "b64":
            text = _as_str(value)
            return None if text is None else encode_b64(decode_b64(text))
        case "int":
            return get_optional_int({"v": value}, "v")
        case "bool":
            return _as_bool(value)
        case "strings" | "bands":
            return _as_list(value, bands=bean_field.kind == "bands")


def _as_list(value: JsonValue, *, bands: bool) -> list[JsonValue] | None:
    if isinstance(value, (str, Mapping)) or not isinstance(value, (list, tuple)):
        return None
    items = [_as_str(item) for item in value]
    if bands:
        return [item if item in _APP_CONNECTION_TYPES else None for item in items]
    return list(items)


def _as_str(value: JsonValue) -> str | None:
    if isinstance(value, str):
        return value
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, (int, float)):
        return str(value)
    return None


def _as_bool(value: JsonValue) -> bool | None:
    if isinstance(value, bool):
        return value
    if isinstance(value, str):
        return value.lower() == "true"
    return None
