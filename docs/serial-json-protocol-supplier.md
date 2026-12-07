---
title: "Serial JSON Protocol"
subtitle: "Dispenser controller and POS terminal"
date: "Version 2.0 (draft for review), December 2026"
---

## Change log

### Version 2.0, December 2026

This version follows the agreed payment flow: the controller starts the payment, the amount is pre-configured in the POS, and the POS uses pre-authorization followed by capture.

| # | Change | Sections |
|--|------------------------------------------------------|-------|
| 1 | The payment flow is now **pre-authorization, then capture**. The POS captures the payment only after a successful dispense. A cancel or a failed dispense voids the authorization. | 1, 6, 7 |
| 2 | The **controller starts the payment**. New message `payment.start`. The controller sends it after startup and after every `session.end`, so the POS is always ready. No physical button is used. | 5, 6, 7.2 |
| 3 | `payment.authorize` is removed. The **amount is pre-configured in the POS application**. The controller does not send a price. | 5, 7 |
| 4 | The controller now makes the **session ID** in `payment.start`. In version 1.0 the POS made it at the card tap. | 3, 7 |
| 5 | `payment.result` has new statuses. `authorized` replaces `approved`. New: `captured`, `capture_failed`, `voided`, `void_failed`. | 7.4 |
| 6 | `vend.confirm` is now sent **after a successful dispense**. It triggers the capture. In version 1.0 it was sent when the customer chose an item. | 7.5 |
| 7 | `payment.cancel` can be sent at any time before the capture and always triggers a void. New reasons: `authorization_timeout`, `item_empty`, `dispense_failed`. | 7.6 |
| 8 | Removed: the 500 ms delay after the tap, the 2 s delay before `session.end`, the 15 s wait after a decline, and the idle `session.end` with session `S-0000`. | 6, 9 |
| 9 | New timing: the controller waits up to 30 s for the capture or void result (proposed). | 9 |
| 10 | New error code `E_NOT_AUTHORIZED`. New fault handling for capture and void. | 8 |
| 11 | Transport: the link is RS232 through the RJ45 port. 115200 baud is the recommended rate. | 2 |
| 12 | The example currency is now AUD. | all examples |

Unchanged: NDJSON framing, message envelope, `ack` and retry, `hello`, error format. The wire version `v` stays `1`, because there is no earlier implementation.

### Version 1.0, November 2026

First issue.

## 1 Overview

This document defines the messages between two devices on a serial (RS232) link:

- **Controller**: the control unit of an unattended perfume dispenser. It reads the push buttons and operates the pumps.
- **POS**: the payment terminal. It reads the card or phone, authorizes the payment and shows the prompts to the customer.

The payment works like this:

1. The controller starts each payment. The amount is pre-configured in the POS, so the controller sends no price.
2. When the customer taps, the POS makes a **pre-authorization**. The amount is held but not captured.
3. The customer chooses one of 5 items.
4. If the dispense is successful, the controller sends a confirmation. The POS then **captures** the payment.
5. If the customer does not choose an item, the item is empty or the dispense fails, the controller sends a cancellation. The POS **voids** the authorization.

## 2 Transport

| Item | Rule |
|--------|----------------------------------------------|
| Link | RS232 through the RJ45 port of the POS |
| Framing | **NDJSON**. One JSON object for each line. Each line ends with `\n` (`0x0A`). Do not use pretty-printed JSON on the wire. |
| Encoding | UTF-8 |
| Maximum line length | 512 bytes, without the `\n`. For a longer line, the receiver sends `nack` with `E_FORMAT`. |
| Serial format | 115200 baud (recommended), 8 data bits, no parity, 1 stop bit, no flow control. The POS supports 2400 to 115200 baud. |
| Unknown fields | The receiver ignores them. This allows later extensions. |
| Unknown `type` | The receiver sends `nack` with `E_UNKNOWN_TYPE`. |
| Invalid JSON | The receiver discards the data up to the next `\n` and sends `nack` with `E_FORMAT`. |
| Case | `type` values are lowercase. Keys are `snake_case`. |

## 3 Message envelope

Each message is one JSON object with these fields.

| Field | Type | Required | Description |
|-----|-----|-------|----------------------------------------|
| `v` | integer | yes | Protocol version. Value: `1`. |
| `type` | string | yes | Message type, for example `payment.start`. |
| `id` | string | yes | Message ID: the sender prefix, a hyphen and a 6-digit counter. Example: `c-000123` (controller), `p-000045` (POS). The counter increases by 1 for each new message and starts at `000001` after a restart. |
| `ref` | string | in `ack` and `nack` | The `id` of the message that is acknowledged. |
| `session` | string | when applicable | Session ID. The controller makes it in `payment.start`. All messages of one sale carry it. Example: `S-0001`. |
| `ts` | string | no | Time in ISO 8601 UTC, for example `2026-12-02T03:01:22Z`. Omit the field if the sender has no valid clock. |
| `data` | object | when applicable | Content of the message. |

Data types:

| Value | Format |
|--------|----------------------------------------------|
| Money | Object `{"value":200,"currency":"AUD"}`. `value` is an **integer in the minor currency unit** (cents). `currency` is the ISO 4217 code. Never use a decimal number. |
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
|----------|-------|------------------------------------------|
| `hello` | both | Start of the link. Exchanges version and device data. |
| `payment.start` | controller | Starts a session. The POS shows the payment screen with the pre-configured amount and waits for the customer. |
| `card.tapped` | POS | The customer touched the reader. The pre-authorization starts. |
| `payment.result` | POS | The result: `authorized`, `declined`, `timeout`, `captured`, `capture_failed`, `voided` or `void_failed`. |
| `vend.confirm` | controller | The dispense was successful. The POS captures the payment. |
| `payment.cancel` | controller | The sale is cancelled. The POS voids the authorization. |
| `session.end` | controller | Closes the session. |
| `ack` | both | Message received. |
| `nack` | both | Message refused. |

## 6 Sales sequence, step by step

Each session starts with `payment.start` and ends with `session.end`. After `session.end`, the controller starts the next session at once, so the POS is always ready for the next customer.

All examples are one line on the wire. In 6.1, the `ack` messages are shown. In 6.2 to 6.7, they are left out.

### 6.1 Normal sale

**Step 1. Startup.** The controller sends `hello`. The POS acknowledges and answers with its own `hello`.

```json
{"v":1,"type":"hello","id":"c-000001","data":{"role":"controller","device_id":"10000000abcdef12","sw_version":"1.3.0","protocol":[1]}}
{"v":1,"type":"ack","id":"p-000001","ref":"c-000001"}
{"v":1,"type":"hello","id":"p-000002","data":{"role":"pos","device_id":"U200-1234567","sw_version":"2.4.1","protocol":[1],"currency":"AUD"}}
{"v":1,"type":"ack","id":"c-000002","ref":"p-000002"}
```

**Step 2. The controller starts the payment.** The controller makes the session ID. The POS shows the payment screen with the pre-configured amount.

```json
{"v":1,"type":"payment.start","id":"c-000003","session":"S-0001"}
{"v":1,"type":"ack","id":"p-000003","ref":"c-000003"}
```

**Step 3. The customer taps a card or a phone.**

```json
{"v":1,"type":"card.tapped","id":"p-000004","session":"S-0001","ts":"2026-12-02T03:01:22Z","data":{"method":"contactless"}}
{"v":1,"type":"ack","id":"c-000004","ref":"p-000004"}
```

`method` values: `contactless`, `qr`, `chip`.

**Step 4. The POS makes the pre-authorization.** The amount is held but not captured. The customer can now choose an item. The controller waits up to 55 s.

```json
{"v":1,"type":"payment.result","id":"p-000005","session":"S-0001","ts":"2026-12-02T03:01:25Z","data":{"status":"authorized","amount":{"value":200,"currency":"AUD"},"transaction_id":"TX-884213","auth_code":"A1B2C3"}}
{"v":1,"type":"ack","id":"c-000005","ref":"p-000005"}
```

**Step 5. The customer chooses item 3.** The controller dispenses the perfume. No message is sent.

**Step 6. The dispense is successful.** The controller confirms. This triggers the capture.

```json
{"v":1,"type":"vend.confirm","id":"c-000006","session":"S-0001","data":{"item":3}}
{"v":1,"type":"ack","id":"p-000006","ref":"c-000006"}
```

**Step 7. The POS captures the payment.**

```json
{"v":1,"type":"payment.result","id":"p-000007","session":"S-0001","ts":"2026-12-02T03:01:31Z","data":{"status":"captured","amount":{"value":200,"currency":"AUD"},"transaction_id":"TX-884213"}}
{"v":1,"type":"ack","id":"c-000007","ref":"p-000007"}
```

**Step 8. The controller closes the session.** The POS goes back to ready.

```json
{"v":1,"type":"session.end","id":"c-000008","session":"S-0001"}
{"v":1,"type":"ack","id":"p-000008","ref":"c-000008"}
```

**Step 9. The controller starts the next session.** This is step 2 again, with the next session ID.

```json
{"v":1,"type":"payment.start","id":"c-000009","session":"S-0002"}
{"v":1,"type":"ack","id":"p-000009","ref":"c-000009"}
```

### 6.2 Payment declined

Steps 1 to 3 are the same as in 6.1.

**Step 4. The POS reports that the payment is declined.**

```json
{"v":1,"type":"payment.result","id":"p-000005","session":"S-0001","ts":"2026-12-02T03:01:25Z","data":{"status":"declined","reason":"card_declined"}}
```

**Step 5. The controller closes the session and starts the next one.**

```json
{"v":1,"type":"session.end","id":"c-000005","session":"S-0001"}
{"v":1,"type":"payment.start","id":"c-000006","session":"S-0002"}
```

### 6.3 POS timeout before the authorization

Steps 1 to 3 are the same as in 6.1.

**Step 4. The POS reports a timeout.**

```json
{"v":1,"type":"payment.result","id":"p-000005","session":"S-0001","ts":"2026-12-02T03:01:40Z","data":{"status":"timeout"}}
```

**Step 5. The controller closes the session and starts the next one.**

```json
{"v":1,"type":"session.end","id":"c-000005","session":"S-0001"}
{"v":1,"type":"payment.start","id":"c-000006","session":"S-0002"}
```

### 6.4 Authorized, but the customer does not choose an item

Steps 1 to 4 are the same as in 6.1.

**Step 5. 55 s pass with no selection.** The controller cancels the sale.

```json
{"v":1,"type":"payment.cancel","id":"c-000006","session":"S-0001","data":{"reason":"selection_timeout"}}
```

**Step 6. The POS voids the authorization.**

```json
{"v":1,"type":"payment.result","id":"p-000006","session":"S-0001","ts":"2026-12-02T03:02:21Z","data":{"status":"voided","amount":{"value":200,"currency":"AUD"},"transaction_id":"TX-884213"}}
```

**Step 7. The controller closes the session and starts the next one.**

```json
{"v":1,"type":"session.end","id":"c-000007","session":"S-0001"}
{"v":1,"type":"payment.start","id":"c-000008","session":"S-0002"}
```

### 6.5 Authorized, but the item is empty or the dispense fails

Steps 1 to 4 are the same as in 6.1. The customer chooses an item, but the controller cannot dispense it.

**Step 5. The controller cancels the sale.**

```json
{"v":1,"type":"payment.cancel","id":"c-000006","session":"S-0001","data":{"reason":"dispense_failed"}}
```

`reason` is `dispense_failed` or `item_empty`.

**Step 6. The POS voids the authorization.** The message is the same as in 6.4 step 6. Then the controller sends `session.end` and `payment.start` as in 6.4 step 7.

### 6.6 Capture fails

Steps 1 to 6 are the same as in 6.1.

**Step 7. The POS cannot capture the payment.**

```json
{"v":1,"type":"payment.result","id":"p-000007","session":"S-0001","ts":"2026-12-02T03:01:31Z","data":{"status":"capture_failed","code":"E_NETWORK","message":"No connection to the payment provider"}}
```

**Step 8. The controller closes the session and starts the next one.** The controller does not retry the capture. The POS completes the payment by its own means.

```json
{"v":1,"type":"session.end","id":"c-000008","session":"S-0001"}
{"v":1,"type":"payment.start","id":"c-000009","session":"S-0002"}
```

### 6.7 The controller cancels before the authorization

This happens when the controller leaves normal operation while the POS waits for a tap.

**Step 1. The controller cancels the open session.**

```json
{"v":1,"type":"payment.cancel","id":"c-000010","session":"S-0003","data":{"reason":"operator"}}
```

**Step 2. The POS leaves the payment screen.** It voids an authorization if there is one. It always answers with `voided`.

```json
{"v":1,"type":"payment.result","id":"p-000010","session":"S-0003","data":{"status":"voided"}}
```

## 7 Message reference

### 7.1 `hello`

Sent once by each device at startup. The `ack` rules in section 4 apply. The protocol has no periodic message.

| `data` field | Type | Description |
|--------|--------|--------------------------------------|
| `role` | string | `controller` or `pos` |
| `device_id` | string | Serial number of the device |
| `sw_version` | string | Software version |
| `protocol` | array of integers | Protocol versions that the device supports |
| `currency` | string | POS only. ISO 4217 code of the POS. The controller compares it with its own currency. |

If there is no common protocol version, the receiver sends `nack` with `E_VERSION`.

### 7.2 `payment.start`

No `data`. The amount is pre-configured in the POS.

The POS shows the payment screen and waits for the customer. It has **no time limit** for the tap. The POS stays ready until it receives a card, `payment.cancel` or `session.end`.

The controller sends `payment.start`:

- after the `hello` exchange at startup,
- after every `session.end`.

If a session is already open, the POS sends `nack` with `E_BUSY`. If the POS cannot start a payment, it sends `nack` with `E_READER` or `E_NETWORK`.

### 7.3 `card.tapped`

| `data` field | Type | Description |
|--------|--------|--------------------------------------|
| `method` | string | `contactless`, `qr` or `chip` |

The POS sends it when the customer taps, before the pre-authorization starts. The controller accepts the message only for the open session.

### 7.4 `payment.result`

| `data` field | Type | Required | Description |
|-------|-----|----------|------------------------------|
| `status` | string | yes | See the table below |
| `amount` | money | for `authorized`, `captured`, `voided` if an authorization existed | Amount of the authorization |
| `transaction_id` | string | for `authorized`, `captured`, and `voided` if an authorization existed | Transaction ID of the payment provider |
| `auth_code` | string | no | Authorization code |
| `reason` | string | for `declined` | `card_declined`, `insufficient_funds`, `card_expired`, `cancelled_by_user` or `other` |
| `code` | string | for `capture_failed`, `void_failed` | Error code from section 8.1 |
| `message` | string | no | Text for people |

| `status` | Meaning | When the POS sends it |
|---------|---------------------------------|-----------|
| `authorized` | Pre-authorization approved. The amount is held. | After `card.tapped` |
| `declined` | The payment is refused. Nothing is held. | After `card.tapped` |
| `timeout` | The POS did not get a result from the payment provider. Nothing is held. | After `card.tapped` |
| `captured` | The payment is captured. The sale is complete. | After `vend.confirm` |
| `capture_failed` | The capture did not succeed. | After `vend.confirm` |
| `voided` | The authorization is released. If nothing was authorized, the session is closed with nothing held. | After `payment.cancel` |
| `void_failed` | The void did not succeed. | After `payment.cancel` |

The controller compares `amount.value` of `authorized` with its configured price. If they are different, it sends `payment.cancel` with the reason `amount_mismatch`.

### 7.5 `vend.confirm`

| `data` field | Type | Description |
|--------|--------|--------------------------------------|
| `item` | integer | Item number, 1 to 5 |

The controller sends it after the dispense is successful. The POS captures the authorized amount and answers with `payment.result` (`captured` or `capture_failed`).

If the POS holds no authorization for the session, it sends `nack` with `E_NOT_AUTHORIZED`.

### 7.6 `payment.cancel`

| `data` field | Type | Description |
|--------|--------|--------------------------------------|
| `reason` | string | See the table below |

| `reason` | Meaning |
|-----------|------------------------------------|
| `selection_timeout` | The customer did not choose an item in time |
| `authorization_timeout` | The POS did not answer after `card.tapped` in time |
| `item_empty` | The chosen item is empty |
| `dispense_failed` | The dispense failed |
| `amount_mismatch` | The authorized amount is not the expected price |
| `operator` | The controller leaves normal operation |

The controller can send `payment.cancel` at any time before `vend.confirm`. The POS voids the authorization if there is one. It always answers with `payment.result` (`voided` or `void_failed`).

### 7.7 `session.end`

No `data`. The controller sends it after the final `payment.result` of a session: `captured`, `capture_failed`, `voided`, `void_failed`, `declined` or `timeout`.

If the POS still holds an authorization when it receives `session.end`, it voids it. It does not capture it.

The POS goes back to ready. The controller then sends `payment.start` for the next session.

## 8 Error codes and fault handling

### 8.1 Error codes

| Code | Meaning |
|-----------|------------------------------------|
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
|--------------------|-------------------------------------|
| No `ack` for `payment.start` after 3 repeats | The controller waits 5 s and sends `payment.start` again. |
| No `ack` for `vend.confirm` or `payment.cancel` after 3 repeats | The controller sends `session.end`. The POS closes the session as described in 7.7. |
| No `payment.result` within 15 s after `card.tapped` | The controller sends `payment.cancel` with the reason `authorization_timeout`. |
| No `captured`, `capture_failed`, `voided` or `void_failed` within 30 s | The controller sends `session.end` and starts the next session. |
| Message for another `session` | The receiver ignores it. The controller never starts a dispense for an old session. |
| `payment.result` that does not fit the state of the session | The receiver ignores it. |
| Restart of the controller during a session | After the new `hello`, the POS voids the open authorization of the old session. |

## 9 Timing

**The controller handles all timing.** The POS does not need its own timers for the items below, except that it keeps the payment screen open without a time limit. The POS only reacts to the messages that it receives.

| Parameter | Value |
|----------------------------------|--------------------|
| Wait for the tap after `payment.start` | No limit |
| Wait for `payment.result` after `card.tapped` | 15 s |
| Time for the customer to choose an item after `authorized` | 55 s |
| Wait for the final `payment.result` after `vend.confirm` or `payment.cancel` | 30 s (proposed) |
| `ack` timeout | 1 s, 3 repeats |
| Repeat of `payment.start` when there is no `ack` | Every 5 s |
