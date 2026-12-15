# tplink-deco-api

Python SDK for accessing and controlling **TP-Link Deco** mesh Wi-Fi routers
via the internal HTTP API. The Deco API uses proprietary RSA/AES
authentication. Goal: programmatic automation without relying on the
official app.

## Always read `CODE_STYLE.md` first

Before creating, renaming or restructuring any file/class/function, **read
[`CODE_STYLE.md`](./CODE_STYLE.md)**. It is the single source of truth for
conventions: language, file organisation, naming, typing, imports,
docstrings, comments, logging, error messages, public API surface,
pre-commit hooks, conventional commits, packaging, releasing, testing,
lint workflow.

## Verification workflow

After every code change, always run lint then tests, in that order, before
declaring the task done:

```bash
uv run ruff format . && uv run ruff check . --fix && uv run mypy src
uv run pytest
```

Both gates mirror CI. Skip this only when the change literally cannot
affect lint or tests (e.g., README-only edits).

## Downstream consumer

The sibling repo `ha-tplink-deco` (Home Assistant integration) depends on
this SDK, pinned with `==` in both its `pyproject.toml` and its
`manifest.json` (the two pins can drift — check both when bumping). Renaming
or removing any symbol re-exported from `tplink_deco_api/__init__.py` breaks
that integration and requires a coordinated version bump there.

## Using the SDK against a live router

Read this before writing scripts that talk to a real Deco (diagnosis, tuning,
an MCP server, …). The API reference is [`README.md`](./README.md); raw
request/response shapes are in [`docs/endpoints/`](./docs/endpoints/README.md).

### Two transports — pick by feature

| Need | Transport | Entry point |
|------|-----------|-------------|
| Reads: nodes, clients, WAN, performance, logs, Wi-Fi config | luci HTTP API | `DecoClient(host, "admin", password)` |
| Reservations, client rename/block, beamforming, fast roaming, speed test, reboot | luci HTTP API | `deco.address_reservations`, `deco.clients`, `deco.wireless`, `deco.speed_test`, `deco.devices` |
| Channel / channel width | app protocol (TPAP) | `deco.app(email).channels` |
| IoT network on/off, main/guest/IoT read | app protocol | `deco.app(email).wireless` |
| Per-client serving node + RSSI, pin a client to a node/band | app protocol | `deco.app(email).clients` |

- TPAP logs in with the **TP-Link ID email that owns the network** plus the
  **same password** as the admin login. `DecoClient.app(email)` reuses the
  host and password.
- `docs/endpoints/tpap.md` lists the TPAP opcode table source; any
  `*_GET` opcode can be read with `app.request(opcode)`. Treat anything that
  is not a GET as a write.

### Firmware quirks (Deco X50, firmware 1.11.1)

- luci Wi-Fi writes (`deco.wireless.set_wlan`, `set_channel`, i.e.
  `admin/wireless?form=wlan` write) fail with HTTP 500 (Lua error
  `attempt to index global 'mode'`). Use the TPAP services instead.
- luci `support_dfs: false` is wrong there: TPAP `get_channel_settings()`
  lists the DFS channels the radio really accepts.
- The luci client list reports some 2.4 GHz clients as `connection_type`
  `"UNKNOWN"` and occasionally an empty `ip`; `AppClient.bands` resolves the
  band from signal strength.
- The web server is fragile: reading many system-log pages (or rebuilding the
  log per page) stalls it for minutes. Use `iter_system_log`, or read only the
  newest few pages with ~1 s between requests.
- Concurrent sessions are allowed but a luci login can return HTTP 403 once;
  retry after a few seconds (max 3 times).

### Safety rules for live routers

1. **Credentials:** read the password and email from files or environment
   variables (e.g. a `chmod 600` file). Never print, log or commit them, and
   never paste them into chat. Mask Wi-Fi passwords in any dump.
2. **Lockout:** wrong TPAP logins count towards a device lockout. Keep
   `verify_owner=True` (it compares `md5(email)` with the discovery `owner`
   hash before sending anything) and never retry a failed TPAP login in a
   loop.
3. **Writes affect the whole household.** Get the owner's approval for each
   write; snapshot the current value first; read back afterwards; check that
   clients come back (`get_client_list()` online count) and know the revert
   call before sending.
4. Channel and width changes restart the radios: Wi-Fi clients drop for about
   `countdown` + 10 s. Locking a client to a node drops that client for up to
   a minute while it re-associates.
5. Use only `*_GET` opcodes and luci `read` operations for exploration;
   `deco.capabilities.probe()` never writes.
6. Never commit real MACs, IPs, SSIDs, device IDs or node names: sanitise test
   fixtures (`192.0.2.x`, `02:00:…`, placeholder IDs).
