# TPAP: the Deco app protocol

The Deco Android app manages settings that luci does not expose (channel and
channel width among them) through TPAP. `TpapClient` implements it. All
integers are big-endian unless noted.

## 1. Discovery (TDP, UDP 20002)

Request: 16-byte header, empty payload.

| Field | Size | Value |
|-------|------|-------|
| version | u8 | 2 |
| reserved | u8 | 0 |
| opcode | u16 | 1 |
| payload_len | u16 | 0 |
| flag | u8 | `0x11` |
| reserved | u8 | 0 |
| serial | u32 | random |
| checksum | u32 | CRC32 of the packet with `0x5A6B7C8D` in this slot |

The reply carries JSON after the same header:
`result.tpap = {port: 30001, tls: 2, pake: [2, 3], noc, dac, user_hash_type: 1}`,
plus `owner` (MD5 hex of the bound TP-Link ID email), `mac`, `device_model`,
`role`. `TpapClient.login()` compares `md5(email)` with `owner` before sending
anything derived from the password.

## 2. Transport: TLS + TSLP

TLS to `tpap.port` without certificate verification (the app trusts any
certificate; SPAKE2+ authenticates the device). Every message is a TSLP frame:

| Field | Size | Value |
|-------|------|-------|
| version | u8 | 1 |
| direction | u8 | 1 request, 2 reply |
| type | u8 | 1 auth, 2 business |
| reserved | u8 | 0 |
| payload_len | u32 | |
| channel | 8 bytes | ASCII, zero-padded: empty for auth, `TMP` for business |
| seq | i32 | |
| crc | u32 | CRC32 of header + payload with `0x92BF30ED` (Java `-1832963859`) in this slot |

## 3. Login (auth frames, random seq each)

Payload: `{"method": "login", "params": {...}}`.

1. `pake_register`: `{sub_method, username, user_random: b64(32 random bytes),
   cipher_suites: [1], encryption: ["aes_128_ccm"], passcode_type: "userpw"}`.
   `username` is `sha256_hex(email)` when `user_hash_type == 1`, `md5_hex(email)`
   when 0. The reply has `dev_random`, `dev_salt`, `dev_share` (base64),
   `iterations` (100000). `extra_crypt` variants are not supported.
2. SPAKE2+ (RFC 9383, P-256, SHA-256, HKDF, HMAC):
   - passcode `"{email}/{password}"`; `w0 || w1 = PBKDF2-HMAC-SHA256(passcode,
     salt, iterations, 80)`, 40 bytes each, reduced mod n.
   - context `SHA256("PAKE V1" || user_random || dev_random)`; both identities
     empty; transcript items prefixed with their u64 little-endian length.
   - `K_main = SHA256(TT)`; `Kcp || Kcv = HKDF(K_main, info="ConfirmationKeys", 64)`;
     `SharedKey = HKDF(K_main, info="SharedKey", 32)`.
3. `pake_share`: `{sub_method, user_share: b64(X uncompressed),
   user_confirm: b64(HMAC(Kcp, Y))}`. The reply has `stok`, `expired` (3600),
   `dev_confirm` (must equal `HMAC(Kcv, X)`) and optionally `start_seq`.

A non-zero `error_code` on `pake_share` means a wrong password and counts
towards a device lockout.

## 4. Session crypto

AES-128-CCM with a 16-byte tag:

- `key = HKDF-SHA256(SharedKey, salt="tp-kdf-salt-aes128-key", info="tp-kdf-info-aes128-key", 16)`
- `iv = HKDF-SHA256(SharedKey, salt="tp-kdf-salt-aes128-iv", info="tp-kdf-info-aes128-iv", 12)`
- `nonce = iv[:8] || i32(TSLP seq)`; the business payload is `ciphertext || tag`.

Outgoing seq: `start_seq + 1`, incrementing, when the device sent `start_seq`;
otherwise a fresh random i32 per frame. Replies are decrypted with their own seq.

## 5. TMP v1 (inside the decrypted business payload)

16-byte header: `1, 1, type u8, err u8, payload_len u16, flag u8, 0,
seq u32 (from 1), crc u32` (CRC32 with `0x5A6B7C8D` in the slot). Data packets
are type 5; `err != 0` is an error. Packets shorter than the header are
4-byte control packets and are skipped.

## 6. AppV2 (the TMP data payload)

20-byte header: `1, 2, opcode u16, packet_type u8, flags u8, txn_id u16,
crc32(all data) i32, total_len i32, offset i32`, then the data slice.

| packet_type | Meaning |
|-------------|---------|
| 2 | DATA_PUSH (request) |
| 3 | DATA_PUSH_ACK |
| 4 | DATA_PULL (ask for reply data at `offset`) |
| 5 | DATA_PULL_ACK (reply data) |
| `\| 0x08` | data is gzip-compressed |

Requests are split into 8156-byte pushes (an exact multiple ends with an empty
push). The reply is a PULL_ACK; if `total_len` exceeds the first slice the
client pulls offsets 8156, 16312, … until complete, then checks the CRC32 and
gunzips when flagged. If the last push is answered with PUSH_ACK the client
sends a PULL at offset 0.

Session token after login: opcode 1 (alloc, empty) returns a 32-character
token; opcode 2 (verify) sends it back; opcode 3 (free) is sent on close.

Business replies are JSON `{"result": {...}, "error_code": 0}`.

## 7. Channel and channel width

| Opcode | Name | Request | Reply `result` |
|--------|------|---------|----------------|
| `0x42F0` (17136) | `BANDWIDTH_SWITCH_INFO_GET` | empty | per band: `channel`, `auto_channel`, `bandwidth`, `auto_bandwidth` (2.4 GHz), `configured_bandwidth`, `recommend_bandwidth`, `support_bandwidth: [{bandwidth, support_channel}]`, `notice`, `auto_switch` |
| `0x42F1` (17137) | `BANDWIDTH_SWITCH_INFO_SET` | see below | `{countdown}` |
| `0x42F2` (17138) | `BANDWIDTH_SWITCH_RESULT_GET` | empty | `{status}`: `success`, `fail` or pending |

Band keys: `band2_4`, `band5`, `band5_2`, `band6`, `band6_2`.

Set payload, as built by the app (`AppRequest.buildTMPRequest` wraps every
command of `mesh.context.base.a`, whose `a()` defaults to `true`; Gson drops
nulls):

```json
{"params": {"band5": {"auto_channel": false, "bandwidth": 160, "channel": 36}},
 "config_version": 1765800000000}
```

The band object holds only `auto_bandwidth` (2.4 GHz, or copied from the read),
`auto_channel`, `bandwidth`, `channel` (omitted when `auto_channel` is true) and
`usb_channel_backoff_status` (copied from the read when present). Choosing
automatic width on 2.4 GHz while it was fixed omits `bandwidth`. After the set,
the app waits `countdown + 8` seconds, then polls `0x42F2` until `success` or
`fail` (giving up after three minutes of errors). The radios restart while the
change applies.

## 8. Clients, nodes and link priority

| Opcode | Name | Request | Reply `result` |
|--------|------|---------|----------------|
| `0x400F` (16399) | `DEVICE_LIST_GET` | empty | `device_list`: per node `device_id`, `mac`, `nickname` (`"custom"` → base64 `custom_nickname`), `role` (`master` / `slave`), `device_model`, `ip`, backhaul `connection_type` and `signal_strength`, … |
| `0x4012` (16402) | `CLIENT_LIST_GET` | empty | `client_list`, `speed_limit_count_max`, `priority_count_max` |
| `0x4013` (16403) | `CLIENT_LIST_SET` | see below | empty |

Each client carries `mac`, base64 `name`, `online`, `client_type`, `ip`, and,
while connected, `linked_device_info`: `device_id` of the serving node,
`connection_type` (e.g. `["band2_4"]`, sometimes `["UNKNOWN"]`),
`signal_strength` / `signal_level` / `rx_rate_list` / `tx_rate_list` per band
(`{"band2_4": -55, "band5": 0}`), `bandwidth`, `encryption_mode`, `mimo`,
`wireless_ver`. `link_priority` is present on some clients:
`{"band_auto": true, "device_auto": true}` or
`{"band": ["band5"], "band_auto": false, "device_auto": true}`.

Set payload, as built by `ClientLinkPriorityActivity.b2` → `d2.u` → `q0.g2`
(`ClientSetParams` serialises `client_list`; `AppRequest` adds the wrapper):

```json
{"params": {"client_list": [{"...": "the full ClientBean of that client",
   "link_priority": {"band": ["band2_4"], "band_auto": false,
                     "device_auto": false, "device_id": "8019..."}}]},
 "config_version": 1765800000000}
```

`link_priority` comes from `W1()`: `band` (one of `band2_4`, `band5`, `band6`)
and `device_id` are omitted when the matching `*_auto` flag is true. The rest
of the object is the `ClientBean` the app parsed from `0x4012`, re-serialised
by Gson: only the fields the bean declares (`access_time`, `brand`,
`client_mesh`, `client_type`, `custom_client_type`, `default_name`,
`enable_isolation`, `enable_priority`, `extra_realtime_status`,
`first_connected`, `has_set_client_type`, `interface`, `ip`,
`last_online_time`, `link_priority`, `linked_device_info`, `mac`, `model`,
`name`, `online`, `online_time`, `owner_id`, `remain_time`, `space_id`,
`speed_limit`, `system_version`, `time_period`, `user_set_name_type`), so
`access_host`, `wire_type` and `history_wire_type` are dropped; primitives
(`enable_priority`, `remain_time`, `user_set_name_type`, every per-band int)
are always written; numeric strings become numbers; and connection types the
app's enum lacks (`"UNKNOWN"`) become `null`.


## 9. Known device quirks

Observed on a Deco X50, firmware 1.11.1:

- The `pake_share` reply has no `start_seq`; every business frame then uses a
  fresh random signed 32-bit `seq` (the app does the same). Replies are
  decrypted with their own TSLP `seq`.
- No AppV2 command is answered until a token is allocated (opcode 1) and
  verified (opcode 2, payload = the token). Free it with opcode 3 on close.
- TCP port 20001 (`tmp_port` in discovery) is closed; only the TPAP port is
  open.
- `band2_4` in `0x42F0` spells `switch_limit` as `swtich_limit`.
- `0x42F0` lists DFS channels (52–64) for `band5` although luci reports
  `support_dfs: false`.
- The client list reports some 2.4 GHz clients as `connection_type`
  `["UNKNOWN"]`; their `signal_strength.band2_4` is still set. The app's enum
  turns that value into `null` when it sends the client back in `0x4013`.
- The `wireless` opcodes use `band5_1` where the channel opcodes use `band5`.

## 10. Finding more opcodes

The opcode → name table is the `map.put(Short.valueOf(…), "TMP_APPV2_OP_…")`
block in the app's `com.tplink.libtpnetwork.mesh.global.a0` class (Deco
Android app, decompiled). Request bodies are the app's `*Bean`/`*Params`
classes serialised by Gson (nulls dropped). Commands built through
`mesh.context.base.a` are wrapped as
`{"params": <bean>, "config_version": <epoch ms>}`. `*_GET` opcodes are safe
to probe with `TpapClient.request(opcode)`; anything else writes.
