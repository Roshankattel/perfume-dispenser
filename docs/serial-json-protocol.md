# Serial JSON protocol: dispenser controller and Android POS (Newland U200)

Status: draft, document version 2.0. This protocol replaces the Nayax MDB-RS232 interface. The software (`perfume_dispenser.py`) does not use it yet. Section 11 lists the changes that are necessary.

The supplier version of this document is `docs/serial-json-protocol-supplier.md` (and the PDF). It has the same protocol, without the internal information in sections 10 to 13.

## Change log

### Version 2.0, December 2026

Source: the e-mail threads "Introduction" and "Updates about software" with Newland (Harrison Chen), 5 November to early December 2026. Section 12 lists the decisions.

| # | Change | Why | Sections |
|---|---|---|---|
| 1 | The payment flow is now **pre-authorization, then capture**. The POS captures only after a successful dispense. A cancel or a failed dispense voids the authorization. | Newland proposal of 23 Nov. Rod agreed on 25 Nov. | 1, 6, 7 |
| 2 | The **controller starts the payment** with the new message `payment.start`. It sends it after startup and after every `session.end`. No physical button. | Controller-triggered option, confirmed by Newland on 30 Nov. | 5, 6, 7.2 |
| 3 | `payment.authorize` is removed. The **amount is pre-configured in the POS app** (GlobalPay). | All items have the same price. | 5, 7 |
| 4 | The controller makes the **session ID** (before: the POS made it at the card tap). | The session now starts before the tap. | 3, 7 |
| 5 | `payment.result` statuses: `authorized` replaces `approved`. New: `captured`, `capture_failed`, `voided`, `void_failed`. | Pre-authorization and capture. | 7.4 |
| 6 | `vend.confirm` is sent **after a successful dispense** (before: when the customer chose an item). It triggers the capture. | Capture only after dispense. | 7.5 |
| 7 | `payment.cancel` can be sent at any time before the capture. New reasons: `authorization_timeout`, `item_empty`, `dispense_failed`. | A cancel must void the authorization. | 7.6 |
| 8 | Removed: `CARD_TAP_DELAY` (500 ms), `POST_DISPENSE_DELAY` (2 s) before `session.end`, the 15 s wait after a decline, and the idle `session.end` with `S-0000`. | No price after the tap. The POS is always ready. | 6, 9 |
| 9 | New controller states: `WAIT_FINAL` replaces `WAIT_CANCEL_ACK`. `IDLE` is no longer a resting state. | New flow. | 5.4 |
| 10 | New timing: wait for the final result (30 s, proposed). The wait after `card.tapped` stays 15 s. | New flow. | 9 |
| 11 | New error code `E_NOT_AUTHORIZED`. New fault handling for capture and void. | New flow. | 8 |
| 12 | Serial format: 115200 baud, RS232 through the RJ45 port. | Newland recommendation of 10 Nov. | 2 |
| 13 | Example currency: AUD (was USD). | The customer is in Australia. | all examples |
| 14 | Removed: the `heartbeat` and `log` messages (earlier drafts). The `dbg` object stays as an internal debug aid. | Session based protocol. | 8 |

Unchanged: NDJSON framing, envelope, `ack` and retry, `hello`, error format. The wire version `v` stays `1`.

### Version 1.0, November 2026

First issue (draft 0.2). Sent to Newland on 8 November. It had the Nayax flow in JSON: the customer taps, the controller sends the price, then the item. Newland reviewed it on 10 November.

## 1 Scope

This document defines the messages between:

- **Controller**: Raspberry Pi that runs `perfume_dispenser.py`. It controls the buttons, the LEDs and the pumps.
- **POS**: Newland U200 (Android) with the GlobalPay payment application. It reads the card or phone, authorizes the payment and shows the prompts to the customer.

The payment works like this:

1. The controller starts each payment. The POS has the amount pre-configured.
2. At the tap, the POS makes a **pre-authorization**. The amount is held, not captured.
3. The customer chooses one of 5 items.
4. After a successful dispense, the controller sends `vend.confirm`. The POS **captures**.
5. If the customer does not choose, the item is empty or the dispense fails, the controller sends `payment.cancel`. The POS **voids**.

### 1.1 Replaces the MDB frames

| MDB frame (Nayax) | New message |
|---|---|
| `10 03 xx xx` Card tap | `card.tapped` |
| `13 00 00 LL 00 01` Select Amount | Removed. `payment.start` (no price) starts the session. |
| `10 05 HH LL` Approved | `payment.result` with `status` `authorized` |
| `10 06` Rejected | `payment.result` with `status` `declined` |
| `10 04` Timeout | `payment.result` with `status` `timeout` |
| `13 02 00 nn` Vend Item (sent when the customer chose) | `vend.confirm` (now sent **after** the dispense) |
| `13 01` Cancel Vend | `payment.cancel` |
| `13 04` End Session | `session.end` |
| `10 00`, `00` ACK | `ack` |

The messages are defined in sections 3 to 7. Items in this document that are new, and not part of the current software, have the label **(new)**.

## 2 Transport

| Item | Rule |
|---|---|
| Link | RS232 through the RJ45 port of the U200. The Pi uses a USB-to-RS232 adapter (`/dev/ttyUSB*`). |
| Framing | **NDJSON**. One JSON object for each line. Each line ends with `\n` (`0x0A`). Do not use pretty-printed JSON on the wire. |
| Encoding | UTF-8 |
| Maximum line length | 512 bytes, without the `\n`. For a longer line, the receiver sends `nack` with `E_FORMAT`. |
| Serial format | 115200 baud (recommended by Newland), 8 data bits, no parity, 1 stop bit, no flow control. The U200 supports 2400 to 115200 baud. |
| Unknown fields | The receiver ignores them. |
| Unknown `type` | The receiver sends `nack` with `E_UNKNOWN_TYPE`. |
| Invalid JSON | The receiver discards the data up to the next `\n` and sends `nack` with `E_FORMAT`. |
| Case | `type` values are lowercase. Keys are `snake_case`. |

## 3 Message envelope

| Field | Type | Required | Description |
|---|---|---|---|
| `v` | integer | yes | Protocol version. Value: `1`. |
| `type` | string | yes | Message type, for example `payment.start`. |
| `id` | string | yes | Message ID: the sender prefix, a hyphen and a 6-digit counter. `c-000123` (controller), `p-000045` (POS). The counter increases by 1 for each new message and starts at `000001` after a restart. |
| `ref` | string | in `ack` and `nack` | The `id` of the message that is acknowledged. |
| `session` | string | when applicable | Session ID. The **controller** makes it in `payment.start`. Example: `S-0001`. |
| `ts` | string | no | Time in ISO 8601 UTC. Omit the field if the sender has no valid clock. |
| `data` | object | when applicable | Content of the message. |
| `dbg` | object | no | Debug information (section 10.3). The receiver must ignore it. |

Data types:

| Value | Format |
|---|---|
| Money | Object `{"value":200,"currency":"AUD"}`. `value` is an **integer in the minor currency unit** (cents). `currency` is the ISO 4217 code. |
| Time interval | Integer in milliseconds. The key name ends with `_ms`. |
| Item number | Integer from 1 to 5 |

## 4 Acknowledgment and retry

Every message must be acknowledged, except `ack` and `nack`.

```json
{"v":1,"type":"ack","id":"p-000002","ref":"c-000001"}
```

- The receiver sends the `ack` when it has received and checked the message. `ack` does not mean that the action is complete.
- The sender waits **1000 ms** for the `ack`. If there is none, it sends the **same message again with the same `id`**, up to **3 times**.
- The receiver keeps the last 16 `id` values. For a repeated `id`, it sends the `ack` again and does **not** do the action again.
- If there is no `ack` after 3 repeats, the sender writes `ACK TIMEOUT` in the log (section 10).

`nack` refuses an invalid message:

```json
{"v":1,"type":"nack","id":"p-000003","ref":"c-000002","data":{"code":"E_BUSY","message":"Session already open"}}
```

## 5 Message types and controller states

### 5.1 Message types

| Type | Sent by | Function |
|---|---|---|
| `hello` | both | Start of the link. Exchanges version and device data. |
| `payment.start` **(new)** | controller | Starts a session. The POS shows the payment screen and waits for the customer. |
| `card.tapped` | POS | The customer touched the reader. The pre-authorization starts. |
| `payment.result` | POS | `authorized`, `declined`, `timeout`, `captured`, `capture_failed`, `voided` or `void_failed`. |
| `vend.confirm` | controller | The dispense was successful. The POS captures. |
| `payment.cancel` | controller | The sale is cancelled. The POS voids. |
| `session.end` | controller | Closes the session. |
| `ack`, `nack` | both | Received, or refused. |

### 5.2 Controller states

| State | Meaning | Exit condition |
|---|---|---|
| `WAIT_CARD_TAP` | The controller sent `payment.start`. The POS waits for the customer. No time limit. All LEDs on. | `card.tapped`: go to `WAIT_APPROVAL`. |
| `WAIT_APPROVAL` | The customer tapped. The POS makes the pre-authorization. All LEDs off. | `authorized`: go to `WAIT_ITEM`. `declined` or `timeout`: `session.end`, next `payment.start`. 15 s without result: `payment.cancel`, go to `WAIT_FINAL`. |
| `WAIT_ITEM` | The payment is authorized. The 55 s timer runs. All LEDs flash. | One button: go to `VENDING`. 55 s: `payment.cancel`, go to `WAIT_FINAL`. |
| `VENDING` | The relay is energized. | Relay time ends: `vend.confirm`, go to `WAIT_FINAL`. |
| `WAIT_FINAL` **(new, replaces `WAIT_CANCEL_ACK`)** | The controller waits for `captured`, `capture_failed`, `voided` or `void_failed`. | Result or 30 s: `session.end`, next `payment.start`, go to `WAIT_CARD_TAP`. |

`IDLE` is no longer a resting state. After `session.end` the controller sends `payment.start` at once. The state `WAIT_ENABLE_ACK` and `ENDING` stay unused.

## 6 Sales sequence, step by step

"Pi state" is the state of the controller **after** the step. All examples are one line on the wire. In 6.1 the `ack` messages are shown. In 6.2 to 6.7 they are left out.

### 6.1 Normal sale

**Step 1. Startup.** Pi state: none yet. The controller sends `hello`. The POS acknowledges and answers with its own `hello`.

```json
{"v":1,"type":"hello","id":"c-000001","data":{"role":"controller","device_id":"10000000abcdef12","sw_version":"1.3.0","protocol":[1]}}
{"v":1,"type":"ack","id":"p-000001","ref":"c-000001"}
{"v":1,"type":"hello","id":"p-000002","data":{"role":"pos","device_id":"U200-1234567","sw_version":"2.4.1","protocol":[1],"currency":"AUD"}}
{"v":1,"type":"ack","id":"c-000002","ref":"p-000002"}
```

**Step 2. The controller starts the payment.** Pi state: `WAIT_CARD_TAP`. All LEDs on. Replaces: nothing (Nayax needed no start).

```json
{"v":1,"type":"payment.start","id":"c-000003","session":"S-0001"}
{"v":1,"type":"ack","id":"p-000003","ref":"c-000003"}
```

**Step 3. The customer taps.** Pi state: `WAIT_APPROVAL`. Old frame: `10 03 xx xx`.

```json
{"v":1,"type":"card.tapped","id":"p-000004","session":"S-0001","ts":"2026-12-02T03:01:22Z","data":{"method":"contactless"}}
{"v":1,"type":"ack","id":"c-000004","ref":"p-000004"}
```

**Step 4. The POS makes the pre-authorization.** Pi state: `WAIT_ITEM`. All LEDs flash. The 55 s timer starts. Old frame: `10 05 00 C8`.

```json
{"v":1,"type":"payment.result","id":"p-000005","session":"S-0001","ts":"2026-12-02T03:01:25Z","data":{"status":"authorized","amount":{"value":200,"currency":"AUD"},"transaction_id":"TX-884213","auth_code":"A1B2C3"}}
{"v":1,"type":"ack","id":"c-000005","ref":"p-000005"}
```

**Step 5. The customer pushes button 3.** Pi state: `VENDING`. The relay for item 3 is on for 1.35 s. **No message.** Old frame `13 02 00 03` was sent here. It moves to step 6.

**Step 6. The relay stops.** Pi state: `WAIT_FINAL`. The controller confirms the dispense.

```json
{"v":1,"type":"vend.confirm","id":"c-000006","session":"S-0001","data":{"item":3}}
{"v":1,"type":"ack","id":"p-000006","ref":"c-000006"}
```

**Step 7. The POS captures.** Pi state: `WAIT_FINAL`.

```json
{"v":1,"type":"payment.result","id":"p-000007","session":"S-0001","ts":"2026-12-02T03:01:31Z","data":{"status":"captured","amount":{"value":200,"currency":"AUD"},"transaction_id":"TX-884213"}}
{"v":1,"type":"ack","id":"c-000007","ref":"p-000007"}
```

**Step 8. The controller closes the session.** Old frame: `13 04`. There is no 2 s delay.

```json
{"v":1,"type":"session.end","id":"c-000008","session":"S-0001"}
{"v":1,"type":"ack","id":"p-000008","ref":"c-000008"}
```

**Step 9. The controller starts the next session.** Pi state: `WAIT_CARD_TAP`. This is step 2 again with the next session ID.

```json
{"v":1,"type":"payment.start","id":"c-000009","session":"S-0002"}
{"v":1,"type":"ack","id":"p-000009","ref":"c-000009"}
```

### 6.2 Payment declined

Steps 1 to 3 are the same as in 6.1.

**Step 4.** Pi state: stays `WAIT_APPROVAL`. Old frame: `10 06`.

```json
{"v":1,"type":"payment.result","id":"p-000005","session":"S-0001","ts":"2026-12-02T03:01:25Z","data":{"status":"declined","reason":"card_declined"}}
```

**Step 5.** The controller closes the session and starts the next one at once. (Before: it waited 15 s.) Pi state: `WAIT_CARD_TAP`.

```json
{"v":1,"type":"session.end","id":"c-000005","session":"S-0001"}
{"v":1,"type":"payment.start","id":"c-000006","session":"S-0002"}
```

### 6.3 POS timeout before the authorization

Steps 1 to 3 are the same as in 6.1.

**Step 4.** Old frame: `10 04`.

```json
{"v":1,"type":"payment.result","id":"p-000005","session":"S-0001","ts":"2026-12-02T03:01:40Z","data":{"status":"timeout"}}
```

**Step 5.** Same as 6.2 step 5.

### 6.4 Authorized, but the customer does not choose an item

Steps 1 to 4 are the same as in 6.1. Pi state: `WAIT_ITEM`.

**Step 5. 55 s pass with no button push (`ITEM_SELECTION_TIMEOUT`).** Pi state: `WAIT_FINAL`. All LEDs off. Old frame: `13 01`.

```json
{"v":1,"type":"payment.cancel","id":"c-000006","session":"S-0001","data":{"reason":"selection_timeout"}}
```

**Step 6. The POS voids the authorization.**

```json
{"v":1,"type":"payment.result","id":"p-000006","session":"S-0001","ts":"2026-12-02T03:02:21Z","data":{"status":"voided","amount":{"value":200,"currency":"AUD"},"transaction_id":"TX-884213"}}
```

**Step 7.** The controller sends `session.end`, then `payment.start` for the next session. Pi state: `WAIT_CARD_TAP`.

### 6.5 Authorized, but the item is empty or the dispense fails

Steps 1 to 4 are the same as in 6.1. The controller has **no sensor** for an empty bottle or a pump fault (refer to open point 4 in section 13). The reasons are defined so that the POS and the controller are ready when a sensor is added.

**Step 5.**

```json
{"v":1,"type":"payment.cancel","id":"c-000006","session":"S-0001","data":{"reason":"dispense_failed"}}
```

`reason` is `dispense_failed` or `item_empty`. Steps 6 and 7 are the same as in 6.4.

### 6.6 Capture fails

Steps 1 to 6 are the same as in 6.1.

**Step 7.** Pi state: `WAIT_FINAL`.

```json
{"v":1,"type":"payment.result","id":"p-000007","session":"S-0001","ts":"2026-12-02T03:01:31Z","data":{"status":"capture_failed","code":"E_NETWORK","message":"No connection to the payment provider"}}
```

**Step 8.** The controller writes `CAPTURE FAILED session=S-0001 transaction_id=...` in the log. It sends `session.end` and starts the next session. The controller does not retry. The POS completes the payment by its own means. The perfume is already dispensed.

### 6.7 The controller cancels before the authorization

This happens when the controller enters test mode while the POS waits for a tap.

**Step 1.** Pi state: test mode.

```json
{"v":1,"type":"payment.cancel","id":"c-000010","session":"S-0003","data":{"reason":"operator"}}
```

**Step 2.** The POS leaves the payment screen. It always answers with `voided`.

```json
{"v":1,"type":"payment.result","id":"p-000010","session":"S-0003","data":{"status":"voided"}}
```

When test mode ends, the controller sends `payment.start` with a new session ID. In test mode the controller sends no other payment messages.

## 7 Message reference

### 7.1 `hello`

Sent once by each device at startup. The protocol has no periodic message.

| `data` field | Type | Description |
|---|---|---|
| `role` | string | `controller` or `pos` |
| `device_id` | string | Pi CPU serial, or POS serial number |
| `sw_version` | string | Software version (`VERSION` in `config.py` for the controller) |
| `protocol` | array of integers | Protocol versions that the device supports |
| `currency` | string | POS only. The controller compares it with `CURRENCY` in `config.py`. |

If there is no common protocol version, the receiver sends `nack` with `E_VERSION`.

### 7.2 `payment.start` (new)

No `data`. The POS has no time limit for the tap. The controller sends it after the `hello` exchange and after every `session.end`. If a session is open, the POS sends `nack` with `E_BUSY`. If the POS cannot start a payment, it sends `nack` with `E_READER` or `E_NETWORK`.

### 7.3 `card.tapped`

| `data` field | Type | Description |
|---|---|---|
| `method` | string | `contactless`, `qr` or `chip` |

The controller accepts it only for the open session, in the state `WAIT_CARD_TAP`. In another state it ignores the message and writes a log line.

### 7.4 `payment.result`

| `data` field | Type | Required | Description |
|---|---|---|---|
| `status` | string | yes | See the table below |
| `amount` | money | for `authorized`, `captured`, `voided` if an authorization existed | Amount of the authorization |
| `transaction_id` | string | for `authorized`, `captured`, `voided` if an authorization existed | Transaction ID of the payment provider. Write it in the log. |
| `auth_code` | string | no | Authorization code |
| `reason` | string | for `declined` | `card_declined`, `insufficient_funds`, `card_expired`, `cancelled_by_user` or `other` |
| `code` | string | for `capture_failed`, `void_failed` | Error code from section 8.1 |
| `message` | string | no | Text for people |

| `status` | Meaning | Sent after |
|---|---|---|
| `authorized` | Pre-authorization approved. Amount held. | `card.tapped` |
| `declined` | Payment refused. Nothing held. | `card.tapped` |
| `timeout` | No result from the payment provider. Nothing held. | `card.tapped` |
| `captured` | Payment captured. Sale complete. | `vend.confirm` |
| `capture_failed` | Capture did not succeed. | `vend.confirm` |
| `voided` | Authorization released. If nothing was authorized, the session is closed with nothing held. | `payment.cancel` |
| `void_failed` | Void did not succeed. | `payment.cancel` |

The controller compares `amount.value` of `authorized` with `ITEM_PRICE`. If they are different, it writes `AMOUNT MISMATCH` in the log and sends `payment.cancel` with the reason `amount_mismatch`. The current software does not do this check.

### 7.5 `vend.confirm`

| `data` field | Type | Description |
|---|---|---|
| `item` | integer | Item number, 1 to 5 |

Sent after the relay has stopped. The POS captures and answers with `captured` or `capture_failed`. If the POS holds no authorization for the session, it sends `nack` with `E_NOT_AUTHORIZED`.

In **test mode** the controller sends no `vend.confirm`.

### 7.6 `payment.cancel`

| `data` field | Type | Description |
|---|---|---|
| `reason` | string | See the table below |

| `reason` | Meaning |
|---|---|
| `selection_timeout` | The customer did not choose an item in 55 s |
| `authorization_timeout` | No `payment.result` within 15 s after `card.tapped` |
| `item_empty` | The chosen item is empty (needs a sensor) |
| `dispense_failed` | The dispense failed (needs a sensor) |
| `amount_mismatch` | The authorized amount is not `ITEM_PRICE` |
| `operator` | Test mode or shutdown |

Can be sent at any time before `vend.confirm`. The POS always answers with `voided` or `void_failed`.

### 7.7 `session.end`

No `data`. Sent after the final `payment.result` of a session. If the POS still holds an authorization, it voids it. It never captures it. The controller then sends `payment.start`.

## 8 Error codes and fault handling

### 8.1 Error codes

| Code | Meaning |
|---|---|
| `E_FORMAT` | Invalid JSON, line too long, or a required field is missing |
| `E_VERSION` | Protocol version not supported |
| `E_UNKNOWN_TYPE` | Unknown `type` |
| `E_BUSY` | A session is already open |
| `E_NO_SESSION` | The `session` is unknown or already closed |
| `E_NOT_AUTHORIZED` | `vend.confirm` for a session without an authorization |
| `E_READER` | Card reader fault |
| `E_NETWORK` | The POS has no connection to the payment provider |
| `E_INTERNAL` | Other fault in the device |

### 8.2 Fault handling

| Condition | Action |
|---|---|
| No `ack` for `payment.start` after 3 repeats | Write `ACK TIMEOUT id=<id>`. Wait 5 s, send `payment.start` again. Sales are not possible until the POS answers. |
| No `ack` for `vend.confirm` or `payment.cancel` after 3 repeats | Write `ACK TIMEOUT id=<id>`. Send `session.end`. The POS closes the session (7.7). |
| No `payment.result` within 15 s after `card.tapped` | Send `payment.cancel` (`authorization_timeout`). Go to `WAIT_FINAL`. |
| No final result within 30 s in `WAIT_FINAL` | Write `FINAL RESULT TIMEOUT session=<s>`. Send `session.end`. Start the next session. |
| Message for another `session` | Ignore it. Write `STALE SESSION`. Never start a dispense for an old session. |
| `payment.result` that does not fit the state | Ignore it. Write the state in the log. |
| Restart of the controller during a session | After the new `hello`, the POS voids the open authorization of the old session. The controller makes a new session ID. |

## 9 Timing

All timing is handled by the controller. The POS needs no timer, except that it keeps the payment screen open without a time limit.

| Parameter | Value | Source |
|---|---|---|
| Wait for the tap after `payment.start` | No limit | (new) |
| Wait for `payment.result` after `card.tapped` | 15 s | `NAYAX_TIMEOUT`. Rename to `AUTHORIZATION_TIMEOUT`. |
| Item selection timeout | 55 s | `ITEM_SELECTION_TIMEOUT` |
| Dispense time | 1.35 s (set on the portal) | `RELAY_DURATION` |
| Wait for the final `payment.result` | 30 s (proposed) | New: `FINAL_RESULT_TIMEOUT` |
| `ack` timeout | 1 s, 3 repeats | New: `ACK_TIMEOUT_MS`, `ACK_RETRIES` |
| Repeat of `payment.start` without `ack` | 5 s | New: `START_RETRY_MS` |
| Removed | | `CARD_TAP_DELAY` (500 ms), `POST_DISPENSE_DELAY` (2 s), `ASCII_TIMEOUT` (100 ms) |

## 10 Debugging

### 10.1 Log format

The controller writes each line as it was sent or received, **without changes**, in the style of the current `TX:` and `RX:` log lines. This replaces the hex dump.

```text
2026-12-02 08:31:22.104 TX: {"v":1,"type":"payment.start","id":"c-000003","session":"S-0001"} | State: WAIT_CARD_TAP
2026-12-02 08:31:22.131 RX: {"v":1,"type":"ack","id":"p-000003","ref":"c-000003"} | State: WAIT_CARD_TAP
```

- Write the time with milliseconds. Use `journalctl` times as a reference when the Pi clock is wrong.
- Write invalid lines as they are, with the prefix `RX-BAD:`. Do not drop them.
- Never write card data in the log. The protocol has no field for the card number. Do not add one.
- Always write `transaction_id` and `session` for `authorized`, `captured`, `voided`, `capture_failed` and `void_failed`. The payment provider report uses them.

```bash
sudo journalctl -u perfume-dispenser -f | grep -E "TX:|RX:|RX-BAD:|ACK TIMEOUT|STALE|AMOUNT MISMATCH|CAPTURE FAILED|FINAL RESULT"
```

### 10.2 Correlation fields

| Field | Use |
|---|---|
| `id` counter | A gap (`p-000004` then `p-000006`) shows a lost message. A repeated number shows a retry. |
| `ref` | Connects each `ack` or `nack` to its message. |
| `session` | Collects all messages of one sale. Filter with `grep S-0001`. |
| `transaction_id` | Connects the log to the payment provider report. |

### 10.3 `dbg` object

The controller adds `dbg` to each message that it sends. The POS ignores it.

```json
{"v":1,"type":"vend.confirm","id":"c-000006","session":"S-0001","data":{"item":3},"dbg":{"state":"VENDING","uptime_ms":812340,"since_last_rx_ms":4120}}
```

| Key | Description |
|---|---|
| `state` | State of the controller when it sent the message |
| `uptime_ms` | Time since the service started |
| `since_last_rx_ms` | Time since the last message from the POS |

Add `SERIAL_DEBUG_FIELDS` in `config.py` to switch `dbg` on and off. Switch it off if the line length gets near 512 bytes. Do **not** put `dbg` in the version that goes to Newland. It is internal.

### 10.4 Troubleshooting

| Symptom | Possible cause | Action |
|---|---|---|
| No `RX:` lines at all | Wrong port or cable. Wrong baud rate. TX and RX swapped. | Check `/dev/ttyUSB0`. Run `ls /dev/tty*` with and without the adapter. Check the baud rate. **Try the other cable (straight-through or crossover).** |
| `RX-BAD:` lines with strange characters | Baud rate or data format differs | Set 115200, 8N1, on both sides. |
| `RX-BAD:` lines with cut JSON | The POS does not end the line with `\n`, or the line is longer than 512 bytes | Check the framing on the POS. |
| Repeated `TX:` of `payment.start` | The POS does not answer. The POS app is not running. | Check the POS screen and the cable. Check `ref` in the `ack`. |
| `nack` with `E_BUSY` for `payment.start` | The POS has an old session open | Send `session.end` for the old session. Check the restart behavior of the POS. |
| The customer taps, nothing happens | The POS did not send `card.tapped` | Check the POS screen. Check that `payment.start` was acknowledged. |
| `AMOUNT MISMATCH` | The amount in the POS app is not `ITEM_PRICE` | Compare `ITEM_PRICE` with the POS configuration. |
| `STALE SESSION` | A late message from a closed sale | Look for the original session in the log. |
| Perfume dispensed, no `captured` | `capture_failed`, no network, or `FINAL RESULT TIMEOUT` | Search the log for the `session`. Check the `transaction_id` at the payment provider. Check the SIM signal on the POS. |
| `voided` but the customer paid | The controller sent `payment.cancel` after a failed dispense | Find the reason in the `payment.cancel` line. |

### 10.5 Bench test without hardware

Newland will test with a PC that simulates the controller. A PC connects to the U200 RS232 port with a USB-to-RS232 adapter. Use the same method to test the controller software without the U200:

```bash
# Terminal 1: make two linked virtual ports
socat -d -d pty,raw,echo=0 pty,raw,echo=0
# It prints two ports, for example /dev/pts/3 and /dev/pts/4

# Terminal 2: play the POS. Read what the controller sends:
cat /dev/pts/4

# Terminal 3: send POS messages by hand
printf '{"v":1,"type":"ack","id":"p-000003","ref":"c-000003"}\n' > /dev/pts/4
printf '{"v":1,"type":"card.tapped","id":"p-000004","session":"S-0001","data":{"method":"contactless"}}\n' > /dev/pts/4
```

Set `TTL_SERIAL_PORT` in `config.py` to `/dev/pts/3` for this test. Keep one text file with the lines of each case in section 6. A small test script can play them. A script that plays the POS side is also what Newland needs for the controller simulator.

To record a real session:

```bash
sudo journalctl -u perfume-dispenser --since "10 min ago" | grep -E "TX:|RX:" > session.log
```

## 11 Changes necessary in the software

These changes are not made yet.

| File | Change |
|---|---|
| `perfume_dispenser.py` | Replace `handle_nayax`, `parse_ascii_hex_string`, `get_mdb_frame_length` and `process_mdb_frame` with a line reader and a JSON parser. Replace `send_mdb_frame` and the `send_*` functions with a function that builds the JSON line and adds `id` and `dbg`. Add the `ack`, the retry, the `id` memory and the `hello`. |
| `perfume_dispenser.py` | Remove `send_select_amount` and the `CARD_TAP_DELAY` block in the main loop. Add `send_payment_start`. The controller sends it at startup and after every `end_session`. |
| `perfume_dispenser.py` | Add the session ID (new for each `payment.start`). Ignore messages for another session. |
| `perfume_dispenser.py` | `send_vend_item` today sends the item when the customer chooses. Change it so that the button only starts the dispense. Send `vend.confirm` from `deactivate_dispenser` when the relay has stopped. The state then goes to `WAIT_FINAL` (new, replaces `WAIT_CANCEL_ACK`). Remove the `waiting_to_end_session` delay (`POST_DISPENSE_DELAY`). |
| `perfume_dispenser.py` | Replace the "Nayax timeout" flag (`item_selection_timeout`) logic. The case "POS timeout after approval" does not exist any more (the POS has no timer after `authorized`). |
| `perfume_dispenser.py` | Send `payment.cancel` (`operator`) when test mode starts while a session is open. Send `payment.start` when test mode ends. |
| `perfume_dispenser.py` | Add the amount check in `payment.result`. Add `CAPTURE FAILED` and `FINAL RESULT TIMEOUT` log lines. |
| `config.py` | Set `TTL_BAUD_RATE` to `115200`. Add `SERIAL_DEBUG_FIELDS`, `ACK_TIMEOUT_MS`, `ACK_RETRIES`, `START_RETRY_MS`, `FINAL_RESULT_TIMEOUT` and `CURRENCY`. Rename `NAYAX_TIMEOUT` to `AUTHORIZATION_TIMEOUT`. Remove `CARD_TAP_DELAY`, `POST_DISPENSE_DELAY` and `ASCII_TIMEOUT`. Update the comments that say "MDB". |
| `docs/technical-specification.md` | Replace section 3.4, section 5.2 and section 6. Update the state table and the LED table (`WAIT_FINAL`). |
| Other | Decide if the same software must still run on the Nayax units (open point 6). |

## 12 Decisions from the Newland correspondence

| Date (2026) | Source | Decision or information |
|---|---|---|
| 5 Nov | Newland | The U200 USB-C port works as USB device (CDC-ACM, `/dev/ttyACM*`), but this disables the USB-A host and Ethernet ports. RS232 through the RJ45 port is preferred. |
| 5 Nov | Newland | A PEC host SDK exists but does not support Linux. A custom serial protocol is the way. |
| 6 Nov | Rod | No customization of the U200. Keep the cost low. The U200 uses its SIM for payment. The Pi gets internet through the U200 Wi-Fi hotspot. |
| 6 Nov | Newland | Newland implements the serial commands in its existing (certified) payment app. |
| 10 Nov | Newland | **RS232: 115200 baud recommended** (supported: 2400, 4800, 9600, 19200, 38400, 57600, 115200). APN is set in the app. SIM bands for Australia: still being checked. |
| 10 Nov | Newland | **The U200 can be powered only through the MDB port.** |
| 10 Nov | Newland | TOMS gives remote management: app updates, parameters, status, deployment. Updates are pushed or checked by the terminal, also at restart. The payment app can start by itself after a power cut. |
| 10 Nov | Newland | Logo and standby video: possible, as a customization. |
| 10 Nov | Newland | **No internet sharing through LAN.** The U200 shares its connection through Wi-Fi hotspot. |
| 17 Nov | Vendcell (Costas) | RS232 and MDB power cable arranged for pick-up by Rod. |
| 20 Nov | Rod | The last batch uses Nayax. No change for at least 90 days. |
| 23 Nov | Newland | Amount pre-configured in the POS app. Two start options. **Pre-authorization and capture.** |
| 25 Nov | Rod | Accepted pre-authorization and capture. Asked for a timeline. |
| 25 Nov | Newland | Timeline from kick-off: week 1 protocol and core functions. Weeks 2 to 3 payment flow, internal tests, first app. Week 4 joint tests (cancel, timeout, dispense failure). |
| 27 Nov | Roshan | The controller starts the payment. A PC can simulate the controller (USB-to-RS232). Rod has straight-through and crossover cables. Asked if 12 V DC through the MDB harness is possible. |
| 30 Nov | Newland | **Controller-triggered start confirmed.** PC simulation accepted. **12 V DC through the MDB-to-DC harness is confirmed.** Asked: is there a physical start button, and when will the protocol be available? |
| Early Dec | Roshan | **No start button.** The Pi starts the payment automatically so that the POS is always ready. The protocol will be shared by Google Docs. Asked Newland which cable to use (straight-through or crossover). |

## 13 Open points

| # | Open point | Owner |
|---|---|---|
| 1 | **Cable:** straight-through or crossover for the U200 and the Pi USB-to-RS232 adapter. Newland has not answered. Rod has both cables. | Newland |
| 2 | **Send the supplier document (version 2.0) to Newland.** Harrison asked for it. Roshan promised it by Google Docs. The development kick-off (week 1) depends on it. | Roshan |
| 3 | **Timeouts:** is 30 s for capture or void acceptable to Newland? Is 15 s for the pre-authorization enough over a SIM connection? | Newland, Roshan |
| 4 | **Dispense failure and empty bottle:** the controller has no sensor. Only `selection_timeout`, `amount_mismatch` and `operator` are used today. A flow sensor or a level sensor needs a hardware change. | Roshan, Rod |
| 5 | **Session end with an open authorization:** the document says the POS voids it. Confirm with Newland and Rod. This matters if `vend.confirm` is lost: the customer then gets the perfume without payment. | Newland, Rod |
| 6 | **Nayax units:** Rod keeps selling Nayax units for at least 90 days. Decide if one software version must support both, with a setting in `config.py`. | Roshan, Rod |
| 7 | **Wi-Fi hotspot conflict:** the controller uses its own Wi-Fi hotspot in test mode. The plan is to use the U200 hotspot for internet. Check how the two work together on one Wi-Fi interface. | Roshan |
| 8 | **Power:** the U200 takes 12 V DC through the MDB port. Check the supply capacity and the cable length on the schematic. | Roshan, Rod |
| 9 | **SIM bands for Australia:** Newland is still checking. | Newland |
| 10 | **Which amount** does the POS app show if the price changes? The price is now set in the POS, not in `config.py`. Both must agree. The controller checks the amount in `authorized`. | Rod |
