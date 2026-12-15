# tplink-deco-api

[![CI](https://github.com/roquerodrigo/tplink-deco-api/actions/workflows/ci.yml/badge.svg)](https://github.com/roquerodrigo/tplink-deco-api/actions/workflows/ci.yml)
[![PyPI](https://img.shields.io/pypi/v/tplink-deco-api)](https://pypi.org/project/tplink-deco-api/)

[![Sponsor](https://img.shields.io/badge/Sponsor-%E2%9D%A4-db61a2?logo=githubsponsors&logoColor=white&style=for-the-badge)](https://github.com/sponsors/roquerodrigo)

Python SDK for controlling **TP-Link Deco** mesh Wi-Fi routers via the internal HTTP API.

## Installation

```bash
pip install tplink-deco-api
```

## Usage

```python
from tplink_deco_api import DecoClient

with DecoClient("192.168.68.1", "admin", "your-password") as deco:
    for client in deco.get_client_list():
        print(client.name, client.ip, client.connection_type)
```

## Two transports

Most features use the router's luci HTTP API through `DecoClient`. Some
settings the Deco app changes through a second protocol, TPAP, available as
`DecoClient.app(email)` (see
[Channel and channel width (app protocol)](#channel-and-channel-width-app-protocol--tpapclientchannels)).

| Feature | luci (`DecoClient`) | TPAP (`deco.app(email)`) |
|---------|---------------------|--------------------------|
| Nodes, clients, WAN, performance, logs | ✓ | clients and nodes with RSSI |
| Reservations, client names, blocking | ✓ | — |
| Beamforming, fast roaming, speed test | ✓ | — |
| Channel and channel width | `set_channel` (fails on some firmware) | ✓ |
| IoT network on/off | `set_wlan` (fails on some firmware) | ✓ |
| Pin a client to a node or band | — | ✓ |

On a Deco X50 with firmware 1.11.1 the luci Wi-Fi write
(`admin/wireless?form=wlan`) returns HTTP 500, so `set_wlan` and
`set_channel` fail there; use the TPAP services.

## Available methods

### Session

| Method | Returns |
|--------|---------|
| `login()` | `LoginResult` |
| `logout()` | `None` |
| `is_authenticated()` | `bool` |

### Typed queries

| Method | Returns |
|--------|---------|
| `get_device_list()` | `list[Device]` |
| `get_device_mode()` | `DeviceMode` |
| `get_wlan_config()` | `WlanConfig` |
| `get_performance()` | `Performance` |
| `get_client_list(deco_mac?)` | `list[ClientDevice]` |
| `get_client_totals(deco_mac?)` | `NetworkTotals` |
| `get_internet_status()` | `InternetStatus` |
| `get_wan_info(device_mac?)` | `WanInfo` |
| `get_dsl_status(device_mac?)` | `DslStatus` |
| `get_wireless_power(device_mac?)` | `WirelessPower` |
| `get_time_settings(device_mac?)` | `TimeSettings` |
| `get_log_types()` | `list[LogType]` |
| `get_system_log(severity, page?)` | `SystemLogPage` |
| `iter_system_log(severity)` | `Iterator[SystemLogPage]` |

`iter_system_log` builds the log once and then reads every page, oldest
first. Prefer it to calling `get_system_log` per page, which rebuilds the log
each time and can make the router's web server time out.

### Client management — `deco.clients`

| Method | Returns |
|--------|---------|
| `update(mac, name, client_type?)` | `None` |
| `remove(mac)` | `None` |
| `get_blocked()` | `list[BlockedClient]` |
| `block(mac, name, client_type)` | `None` |
| `unblock(mac)` | `None` |

`update` always sends the name: the firmware ignores an edit that does not
carry one, so pass the current name to change only the device type. `remove`
forgets an offline client; the router lists it again if it reconnects.

### Fixed IPs — `deco.address_reservations`

| Method | Returns |
|--------|---------|
| `get_table()` | `AddressReservationTable` |
| `add(reservation)` | `None` |
| `modify(current, replacement)` | `None` |
| `remove(mac)` | `None` |

```python
from tplink_deco_api import AddressReservation, DecoClient

with DecoClient("192.168.68.1", "admin", "your-password") as deco:
    deco.address_reservations.add(AddressReservation("AA:BB:CC:DD:EE:FF", "192.168.68.50"))
    deco.clients.update("AA:BB:CC:DD:EE:FF", "Living Room TV")
```

MAC addresses are accepted with `:` or `-` separators. Malformed MAC or IPv4
input raises `ValueError` before any request is sent.

### LAN address — `deco.network`

| Method | Returns |
|--------|---------|
| `get_lan_ip(device_mac?)` | `LanIp` |
| `set_lan_ip(ip, mask, device_mac?)` | `None` |

`set_lan_ip` moves the router to a new address, so the current session stops
answering; open a new `DecoClient` on the new IP.

### Wi-Fi — `deco.wireless`

| Method | Returns |
|--------|---------|
| `get_fast_roaming()` | `bool` |
| `set_fast_roaming(*, enable)` | `None` |
| `get_beamforming()` | `bool` |
| `set_beamforming(*, enable)` | `None` |
| `get_ht160_enabled()` | `bool` |
| `get_operation_mode()` | `str` |
| `get_bridge()` | `WirelessBridge` |
| `set_wlan(band, *, guest?, ssid?, password?, enable?)` | `None` |
| `set_channel(band, *, channel?, channel_width?)` | `None` |

`set_wlan` sends only the arguments you pass; SSID and password are
base64-encoded for you. `set_channel` changes a band's host network:
`channel` is a channel number valid for the band or `"auto"`, and
`channel_width` is one of `HT20`, `HT40`, `HT80` or `HT160`. Bad values raise
`ValueError` before anything is sent.

### Channel and channel width (app protocol) — `TpapClient.channels`

Some firmware ignores `set_channel` over luci. The Deco app changes the
channel through a second protocol, TPAP (TLS on port 30001, SPAKE2+ login,
AES-CCM frames), which `TpapClient` speaks. It logs in with the **TP-Link ID**
that owns the network (`email`) and the same password as the admin login.

```python
from tplink_deco_api import DecoClient, TpapClient

with DecoClient("192.168.0.1", "admin", "password").app("me@example.com") as app:
    settings = app.channels.get_channel_settings()
    print(settings.band5.channel, settings.band5.bandwidth, settings.band5.auto_channel)
    app.channels.set_channel_settings("band5", channel=36)        # fixed channel
    app.channels.set_channel_settings("band2_4", bandwidth="auto")  # auto width

# or standalone
with TpapClient("192.168.0.1", "me@example.com", "password") as app:
    ...
```

| Method | Returns |
|--------|---------|
| `DecoClient.app(email, *, timeout?)` | `TpapClient` (not logged in) |
| `TpapClient(host, email, password, *, port?, timeout?, verify_owner?)` | — |
| `login()` / `close()` | `None` |
| `request(opcode, payload?)` | `JsonObject` (`result` of the reply) |
| `request_raw(opcode, payload?)` | `bytes` |
| `channels.get_channel_settings()` | `ChannelSettings` |
| `channels.set_channel_settings(band, *, channel?, bandwidth?)` | `ChannelSwitchResult` |
| `channels.get_switch_status()` | `str` (`"success"`, `"fail"`, …) |
| `wireless.get_wireless_settings()` | `AppWirelessSettings` |
| `wireless.set_iot_network(*, enable)` | `None` |
| `clients.get_clients()` | `list[AppClient]` |
| `clients.get_nodes()` | `list[AppNode]` |
| `clients.set_link_priority(mac, *, device_id?, band?)` | `None` |
| `discover(host, *, timeout?)` | `TdpInfo` |

Bands are `band2_4`, `band5`, `band5_2`, `band6` and `band6_2`. `channel` and
`bandwidth` take an integer or `"auto"` (automatic width exists on `band2_4`
only); both are checked against a fresh read of the supported widths and
channels, and invalid values raise `ValueError` before anything is sent. If
only the width changes and the fixed channel is not usable at the new width,
the band falls back to automatic channel, as the app does. Applying a change
restarts the radios: Wi-Fi clients drop for about `countdown` seconds.

`app.wireless` reads the main, guest and IoT network of every band
(`band2_4`, `band5_1`, …) and turns the IoT network on or off, which some
firmware rejects over luci:

```python
with DecoClient("192.168.0.1", "admin", "password").app("me@example.com") as app:
    print(app.wireless.get_wireless_settings().iot_enabled)
    app.wireless.set_iot_network(enable=False)
```

`set_iot_network` sends what the app's IoT switch sends: only the `iot` object
of each band, copied from a fresh read with `enable` changed, so the IoT SSID,
password and security stay as they are and the main and guest networks are
not touched. Turning it off covers `band2_4`, `band5_1` and `band5_2`;
turning it on covers `band2_4` only, as the app does. IoT passwords are kept
in `AppIotNetwork.password` but left out of its `repr`.

`app.clients` lists clients with the node serving them (`device_id`), their
signal strength per band and their link priority, lists the nodes
(`AppNode.device_id`, `mac`, `nickname`, `role`), and pins a client to a node
and/or band as the app's Link Priority screen does:

```python
with DecoClient("192.168.0.1", "admin", "password").app("me@example.com") as app:
    nodes = {node.device_id: node.nickname for node in app.clients.get_nodes()}
    for client in app.clients.get_clients():
        print(client.mac, nodes.get(client.device_id), client.bands, client.signal_strength)
    app.clients.set_link_priority("AA:BB:CC:DD:EE:FF", device_id=next(iter(nodes)), band="band2_4")
    app.clients.set_link_priority("AA:BB:CC:DD:EE:FF")  # back to automatic
```

`device_id` and `band` (`band2_4`, `band5` or `band6`) default to `None`,
meaning automatic. The MAC, band and node are validated against a fresh read
before anything is sent; the request carries the client's full record from
that read with only `link_priority` replaced, as the app sends it.
`AppClient.bands` replaces the firmware's `"UNKNOWN"` connection type with the
band that reports a non-zero signal strength; `connection_type` keeps the raw
value. The luci client list has no per-band signal, so `ClientDevice` is
unchanged.

`login()` first runs TDP discovery (UDP 20002) and raises
`AuthenticationError` without sending the password when the device is not
bound to `email`: failed TPAP logins count towards a lockout. Pass
`verify_owner=False` to skip that check. The protocol is described in
[`docs/endpoints/tpap.md`](./docs/endpoints/tpap.md).

### Mesh nodes — `deco.devices`

| Method | Returns |
|--------|---------|
| `reboot(*macs)` | `None` |

`reboot` takes node MACs as returned by `get_device_list()`; rebooting the
gateway drops the session.

### Speed test — `deco.speed_test`

| Method | Returns |
|--------|---------|
| `get_result()` | `SpeedTestResult` |
| `start()` | `None` |
| `stop()` | `None` |
| `run(*, timeout?, poll_interval?, sleep?)` | `SpeedTestResult` |

`run` starts a test and polls until it finishes. If it is still running after
`timeout` seconds (default 120), it stops the test and raises `DecoError`.
`SpeedTestResult.down_speed` and `up_speed` are `None` until a test has
produced a result.

### Supported endpoints — `deco.capabilities`

| Method | Returns |
|--------|---------|
| `probe(interval?)` | `list[EndpointCapability]` |

`probe` sends every documented read (never a write) and tells you, per
`path` + `form`, whether this model answers it: `ok`, `empty`, `absent`
(HTTP 404, module not in the firmware) or `error` (with the HTTP status or
`error_code`). It takes under a minute.

### Raw access

`request(path, form, data)` and `request_list(path, form, data)` send an
authenticated, encrypted request to any endpoint and return the decrypted
`result` (as an object or a list respectively). Use them for the endpoints
that have no typed wrapper yet — the full catalogue is documented in
[`docs/endpoints/`](./docs/endpoints/README.md).

## Models

Every method returns typed dataclasses — no generic dictionaries.

```python
client.mac              # "AA:BB:CC:DD:EE:FF"
client.name             # "MacBook Pro"
client.ip               # "192.168.68.10"
client.connection_type  # "band6"
client.online           # True

device.device_model     # "BE65"
device.software_ver     # "1.2.10 Build 20251229"
device.connection_type  # ("band2_4", "band5") or ("wired",)
device.is_wired_backhaul        # False
device.signal_strength.band5    # -51 (dBm)
device.tx_rate_list.band5       # 1441 (Mbps)
device.backhaul_speed           # 1000 on a wired satellite, else None

wlan.band2_4.host.ssid      # "My Network"
wlan.band2_4.guest.password # "guest-password"

perf.cpu_usage  # 0.03
perf.mem_usage  # 0.42
```

## Requirements

- Python 3.14+
- TP-Link Deco router reachable on the local network

## Support

This SDK is built and maintained on personal time, on hardware bought for the purpose. If it is useful to you, consider [sponsoring the work](https://github.com/sponsors/roquerodrigo) — it keeps the devices, the testing and the releases coming.

## License

[MIT](./LICENSE)
