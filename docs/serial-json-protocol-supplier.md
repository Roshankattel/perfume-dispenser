---
title: "Serial JSON Protocol"
subtitle: "Dispenser controller and POS terminal"
date: "Version 1.0 (draft for review), November 2026"
---

## 1 Overview

This document defines the messages between two devices on a serial (RS232) link:

- **Controller**: the control unit of an unattended perfume dispenser. It reads the push buttons and operates the pumps.
- **POS**: the payment terminal. It reads the card or phone, authorizes the payment and shows the prompts to the customer.

The customer pays first, then selects one of 5 items. The controller sends the price and the item. The POS decides whether the payment succeeds.

## 2 Transport

| Item | Rule |
|---|---|
| Framing | **NDJSON**. One JSON object for each line. Each line ends with `\n` (`0x0A`). Do not use pretty-printed JSON on the wire. |
| Encoding | UTF-8 |
| Maximum line length | 512 bytes, without the `\n`. For a longer line, the receiver sends `nack` with `E_FORMAT`. |
| Serial format | Proposed: 115200 baud, 8 data bits, no parity, 1 stop bit, no flow control. The final values follow the POS specification. |
| Unknown fields | The receiver ignores them. This allows later extensions. |
| Unknown `type` | The receiver sends `nack` with `E_UNKNOWN_TYPE`. |
| Invalid JSON | The receiver discards the data up to the next `\n` and sends `nack` with `E_FORMAT`. |
| Case | `type` values are lowercase. Keys are `snake_case`. |

## 3 Message envelope

Each message is one JSON object with these fields.

| Field | Type | Required | Description |
|---|---|---|---|
| `v` | integer | yes | Protocol version. Value: `1`. |
| `type` | string | yes | Message type, for example `payment.authorize`. |
| `id` | string | yes | Message ID: the sender prefix, a hyphen and a 6-digit counter. Example: `c-000123` (controller), `p-000045` (POS). The counter increases by 1 for each new message and starts at `000001` after a restart. |
| `ref` | string | in `ack` and `nack` | The `id` of the message that is acknowledged. |
| `session` | string | when applicable | Session ID. The POS makes it when the customer taps. All messages of one sale carry it. Example: `S-0001`. |
| `ts` | string | no | Time in ISO 8601 UTC, for example `2026-11-08T03:01:22Z`. Omit the field if the sender has no valid clock. |
| `data` | object | when applicable | Content of the message. |

Data types:

| Value | Format |
|---|---|
| Money | Object `{"value":200,"currency":"USD"}`. `value` is an **integer in the minor currency unit** (cents). `currency` is the ISO 4217 code. Never use a decimal number. |
| Time interval | Integer in milliseconds. The key name ends with `_ms`. |
| Item number | Integer from 1 to 5 |

## 4 Acknowledgment and retry

Every message must be acknowledged, except `ack` and `nack`.

```json
{"v":1,"type":"ack","id":"p-000002","ref":"c-000001"}
```

- The receiver sends the `ack` when it has received and checked the message. `ack` does not mean that the action is complete. The result comes in a separate message.
- The sender waits **1000 ms** for the `ack`. If there is none, it sends the **same message again with the same `id`**. It does this up to **3 times**.
- The receiver keeps the last 16 `id` values. For a repeated `id`, it sends the `ack` again and does **not** do the action again.

`nack` refuses an invalid message:

```json
{"v":1,"type":"nack","id":"p-000003","ref":"c-000002","data":{"code":"E_BUSY","message":"Session already open"}}
```

## 5 Message types

| Type | Sent by | Function |
|---|---|---|
| `hello` | both | Start of the link. Exchanges version and device data. |
| `card.tapped` | POS | The customer touched the reader. |
| `payment.authorize` | controller | The price. The POS starts the authorization. |
| `payment.result` | POS | The result of the authorization: approved, declined or timeout. |
| `vend.confirm` | controller | The customer chose an item. The dispense starts. |
| `payment.cancel` | controller | The controller cancels an approved payment. |
| `session.end` | controller | Closes the session. |
| `ack` | both | Message received. |
| `nack` | both | Message refused. |

## 6 Sales sequence, step by step

All examples are one line on the wire.

### 6.1 Normal sale

**Step 1. Startup.** The controller sends `hello`.

```json
{"v":1,"type":"hello","id":"c-000001","data":{"role":"controller","device_id":"10000000abcdef12","sw_version":"1.3.0","protocol":[1]}}
```

The POS acknowledges and answers with its own `hello`:

```json
{"v":1,"type":"ack","id":"p-000001","ref":"c-000001"}
{"v":1,"type":"hello","id":"p-000002","data":{"role":"pos","device_id":"U200-1234567","sw_version":"2.4.1","protocol":[1],"currency":"USD"}}
{"v":1,"type":"ack","id":"c-000002","ref":"p-000002"}
```

**Step 2. The customer taps a card or a phone.** The POS makes the session ID.

```json
{"v":1,"type":"card.tapped","id":"p-000003","session":"S-0001","ts":"2026-11-08T03:01:22Z","data":{"method":"contactless"}}
```

`method` values: `contactless`, `qr`, `chip`.

The controller sends the `ack`:

```json
{"v":1,"type":"ack","id":"c-000003","ref":"p-000003"}
```

**Step 3. The controller waits 500 ms, then sends the price.**

```json
{"v":1,"type":"payment.authorize","id":"c-000004","session":"S-0001","data":{"amount":{"value":200,"currency":"USD"}}}
```

**Step 4. The POS acknowledges.**

```json
{"v":1,"type":"ack","id":"p-000004","ref":"c-000004"}
```

**Step 5. The POS reports that the payment is approved.** The customer can now choose an item. The controller waits up to 55 s.

```json
{"v":1,"type":"payment.result","id":"p-000005","session":"S-0001","ts":"2026-11-08T03:01:25Z","data":{"status":"approved","amount":{"value":200,"currency":"USD"},"transaction_id":"TX-884213","auth_code":"A1B2C3"}}
```

The controller sends the `ack`:

```json
{"v":1,"type":"ack","id":"c-000005","ref":"p-000005"}
```

**Step 6. The customer chooses item 3.** The controller starts the dispense.

```json
{"v":1,"type":"vend.confirm","id":"c-000006","session":"S-0001","data":{"item":3}}
```

**Step 7. The POS acknowledges.**

```json
{"v":1,"type":"ack","id":"p-000006","ref":"c-000006"}
```

**Step 8. The dispense ends. The controller waits 2 s, then closes the session.**

```json
{"v":1,"type":"session.end","id":"c-000007","session":"S-0001"}
```

**Step 9. The POS acknowledges and goes back to ready.**

```json
{"v":1,"type":"ack","id":"p-000007","ref":"c-000007"}
```

After step 9, the controller waits for the next `card.tapped`. This is step 2 again, with the next session ID.

### 6.2 Payment declined

Steps 1 to 4 are the same as in 6.1.

**Step 5. The POS reports that the payment is declined.**

```json
{"v":1,"type":"payment.result","id":"p-000005","session":"S-0001","ts":"2026-11-08T03:01:25Z","data":{"status":"declined","reason":"card_declined"}}
```

**Step 6. 15 s after the last message, the controller closes the session.**

```json
{"v":1,"type":"session.end","id":"c-000006","session":"S-0001"}
```

### 6.3 POS timeout while it waits for the approval

Steps 1 to 4 are the same as in 6.1.

**Step 5. The POS reports a timeout.**

```json
{"v":1,"type":"payment.result","id":"p-000005","session":"S-0001","ts":"2026-11-08T03:01:40Z","data":{"status":"timeout"}}
```

**Step 6. The controller closes the session at once.**

```json
{"v":1,"type":"session.end","id":"c-000006","session":"S-0001"}
```

### 6.4 Approved, but the customer does not choose an item

Steps 1 to 5 are the same as in 6.1.

**Step 6. 55 s pass with no selection.** The controller cancels the approved payment.

```json
{"v":1,"type":"payment.cancel","id":"c-000006","session":"S-0001","data":{"reason":"selection_timeout"}}
```

**Step 7. The POS acknowledges the cancel.** The POS must release or void the approved payment.

```json
{"v":1,"type":"ack","id":"p-000006","ref":"c-000006"}
```

**Step 8. The controller waits 2 s, then closes the session.**

```json
{"v":1,"type":"session.end","id":"c-000007","session":"S-0001"}
```

### 6.5 POS timeout after the approval

Steps 1 to 5 are the same as in 6.1.

**Step 6. The POS reports a timeout.** The controller keeps the session open.

```json
{"v":1,"type":"payment.result","id":"p-000006","session":"S-0001","ts":"2026-11-08T03:02:10Z","data":{"status":"timeout"}}
```

**Step 7. The customer chooses item 3 before the 55 s end.** The controller starts the dispense but does **not** send `vend.confirm`.

**Step 8. The dispense ends. The controller waits 2 s, then closes the session.**

```json
{"v":1,"type":"session.end","id":"c-000007","session":"S-0001"}
```

If the customer does not choose an item, the flow continues as in 6.4.

### 6.6 No tap (idle timeout)

If the controller receives no message for 15 s while it waits for a tap, it sends `session.end`. There is no session yet, so the session ID is `S-0000`. The POS ignores the message and sends `ack`.

```json
{"v":1,"type":"session.end","id":"c-000003","session":"S-0000"}
```

## 7 Message reference

### 7.1 `hello`

Sent once by each device at startup. The `ack` rules in section 4 apply. The protocol has no periodic message.

| `data` field | Type | Description |
|---|---|---|
| `role` | string | `controller` or `pos` |
| `device_id` | string | Serial number of the device |
| `sw_version` | string | Software version |
| `protocol` | array of integers | Protocol versions that the device supports |
| `currency` | string | POS only. ISO 4217 code of the POS. The controller compares it with its own currency. |

If there is no common protocol version, the receiver sends `nack` with `E_VERSION`.

### 7.2 `card.tapped`

| `data` field | Type | Description |
|---|---|---|
| `method` | string | `contactless`, `qr` or `chip` |

The controller accepts the message only when no session is open. In another state it ignores the message.

### 7.3 `payment.authorize`

| `data` field | Type | Description |
|---|---|---|
| `amount` | money | The price of one item |

### 7.4 `payment.result`

| `data` field | Type | Required | Description |
|---|---|---|---|
| `status` | string | yes | `approved`, `declined` or `timeout` |
| `amount` | money | if `approved` | Approved amount |
| `transaction_id` | string | if `approved` | Transaction ID of the payment provider |
| `auth_code` | string | no | Authorization code |
| `reason` | string | if `declined` | `card_declined`, `insufficient_funds`, `card_expired`, `cancelled_by_user` or `other` |

The controller compares `amount.value` with the requested price. If they are different, it sends `payment.cancel` with the reason `amount_mismatch`.

### 7.5 `vend.confirm`

| `data` field | Type | Description |
|---|---|---|
| `item` | integer | Item number, 1 to 5 |

### 7.6 `payment.cancel`

| `data` field | Type | Description |
|---|---|---|
| `reason` | string | `selection_timeout`, `amount_mismatch` or `operator` |

### 7.7 `session.end`

No `data`. The POS shows the ready screen after it.

## 8 Error codes and fault handling

### 8.1 Error codes

| Code | Meaning |
|---|---|
| `E_FORMAT` | Invalid JSON, line too long, or a required field is missing |
| `E_VERSION` | Protocol version not supported |
| `E_UNKNOWN_TYPE` | Unknown `type` |
| `E_BUSY` | A session is already open |
| `E_NO_SESSION` | The `session` is unknown or already closed |
| `E_AMOUNT` | The POS does not accept the amount or the currency |
| `E_READER` | Card reader fault |
| `E_NETWORK` | The POS has no connection to the payment provider |
| `E_INTERNAL` | Other fault in the device |

### 8.2 Fault handling

| Condition | Action |
|---|---|
| No `ack` after 3 repeats | The sender stops the repeats. The session ends with the timers in section 9. |
| Message for another `session` | The receiver ignores it. The controller never starts a dispense for an old session. |
| `payment.result` when no authorization is open | The receiver ignores it. |
| Restart of the controller during a session | After the new `hello`, the POS cancels or voids the open session. |

## 9 Timing

**The controller handles all timing.** The POS does not need its own timers for the items below. The POS only reacts to the messages that it receives.

| Parameter | Value |
|---|---|
| Delay from `card.tapped` to `payment.authorize` | 500 ms |
| Time for the customer to choose an item after approval | 55 s |
| Delay before `session.end` after the dispense or after the cancel `ack` | 2 s |
| Maximum time without a message | 15 s |
| `ack` timeout | 1 s, 3 repeats |
