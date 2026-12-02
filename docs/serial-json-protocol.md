# Serial JSON protocol: dispenser controller and Android POS

Status: draft 0.2. This protocol replaces the Nayax MDB-RS232 interface. The software (`perfume_dispenser.py`) does not use it yet. Section 11 lists the changes that are necessary.

## 1 Scope

This document defines the messages between:

- **Controller**: Raspberry Pi that runs `perfume_dispenser.py`. It controls the buttons, the LEDs and the pumps.
- **POS**: Android payment terminal. It reads the card or phone, authorizes the payment and shows the prompts to the customer.

The sales flow is the same as the current Nayax flow (refer to `docs/technical-specification.md`, section 5.2). The customer taps first. Then the controller sends the price. Only the message format changes. The state machine does not change.

Items in this document that are new, and not part of the current software, have the label **(new)**.

## 2 Transport

| Item | Rule |
|---|---|
| Framing | **NDJSON**. One JSON object for each line. Each line ends with `\n` (`0x0A`). Do not use pretty-printed JSON on the wire. |
| Encoding | UTF-8 |
| Maximum line length | 512 bytes, without the `\n`. For a longer line, the receiver sends `nack` with `E_FORMAT`. |
| Serial format | 115200 baud, 8 data bits, no parity, 1 stop bit, no flow control. **Not confirmed.** Confirm the values with the POS supplier. |
| Unknown fields | The receiver ignores them. This allows later extensions. |
| Unknown `type` | The receiver sends `nack` with `E_UNKNOWN_TYPE`. |
| Invalid JSON | The receiver discards the data up to the next `\n` and sends `nack` with `E_FORMAT`. The software does not stop. |
| Case | `type` values are lowercase. Keys are `snake_case`. |

## 3 Message envelope

Each message is one JSON object with these fields.

| Field | Type | Required | Description |
|---|---|---|---|
| `v` | integer | yes | Protocol version. Value: `1`. |
| `type` | string | yes | Message type, for example `payment.authorize`. |
| `id` | string | yes | Message ID. It is the sender prefix, a hyphen and a 6-digit counter: `c-000123` (controller), `p-000045` (POS). The counter increases by 1 for each new message and starts at `000001` after a restart. |
| `ref` | string | in `ack` and `nack` | The `id` of the message that is acknowledged. |
| `session` | string | when applicable | Session ID. The POS makes it when the customer taps. All messages of one sale carry it. Example: `S-0001`. |
| `ts` | string | no | Time in ISO 8601 UTC, for example `2026-11-08T03:01:22Z`. Omit the field if the sender has no valid clock. |
| `data` | object | when applicable | Content of the message. |
| `dbg` | object | no | Debug information (section 8.3). The receiver must ignore it. |

Data types:

| Value | Format |
|---|---|
| Money | Object `{"value":200,"currency":"USD"}`. `value` is an **integer in the minor currency unit** (cents). `currency` is the ISO 4217 code. Never use a decimal number. |
| Time interval | Integer in milliseconds. The key name ends with `_ms`. |
| Item number | Integer from 1 to 5 |

## 4 Acknowledgment and retry

Every message must be acknowledged, except `ack`, `nack` and `log`.

```json
{"v":1,"type":"ack","id":"p-000002","ref":"c-000001"}
```

- The receiver sends the `ack` when it has received and checked the message. `ack` does not mean that the action is complete. The result comes in a separate message.
- The sender waits **1000 ms** for the `ack`. If there is none, it sends the **same message again with the same `id`**. It does this up to **3 times**.
- The receiver keeps the last 16 `id` values. For a repeated `id`, it sends the `ack` again and does **not** do the action again.
- If there is no `ack` after 3 repeats, the sender writes `ACK TIMEOUT` in the log (section 8).

`nack` refuses an invalid message:

```json
{"v":1,"type":"nack","id":"p-000003","ref":"c-000002","data":{"code":"E_BUSY","message":"Session already open"}}
```

## 5 Message types

| Type | Sent by | Replaces (MDB) | Function |
|---|---|---|---|
| `hello` | both | (new) | Start of the link. Exchanges version and device data. |
| `card.tapped` | POS | `10 03 xx xx` | The customer touched the reader. |
| `payment.authorize` | controller | `13 00 00 LL 00 01` (Select Amount) | The price. The POS starts the authorization. |
| `payment.result` | POS | `10 05` Approved, `10 06` Rejected, `10 04` Timeout | The result of the authorization. |
| `vend.confirm` | controller | `13 02 00 nn` (Vend Item) | The customer chose an item. The dispense starts. |
| `payment.cancel` | controller | `13 01` (Cancel Vend) | The controller cancels an approved payment. |
| `session.end` | controller | `13 04` (End Session) | Close the session. |
| `ack` | both | `10 00`, `00` | Message received. |
| `nack` | both | (new) | Message refused. |
| `log` | POS | (new) | Diagnostic text from the POS. |

## 6 Sales sequence, step by step

The state names are the names in `docs/technical-specification.md`, section 5.2.3. "Pi state" is the state of the controller **after** the step. All examples are one line on the wire.

### 6.1 Normal sale

**Step 1. Startup.** Pi state: `WAIT_CARD_TAP`. LEDs are on. The controller sends `hello` **(new)**.

```json
{"v":1,"type":"hello","id":"c-000001","data":{"role":"controller","device_id":"10000000abcdef12","sw_version":"1.3.0","protocol":[1]}}
```

The POS acknowledges and answers with its own `hello`:

```json
{"v":1,"type":"ack","id":"p-000001","ref":"c-000001"}
{"v":1,"type":"hello","id":"p-000002","data":{"role":"pos","device_id":"U200-1234567","sw_version":"2.4.1","protocol":[1],"currency":"USD"}}
{"v":1,"type":"ack","id":"c-000002","ref":"p-000002"}
```

**Step 2. The customer taps a card or a phone.** Pi state: `WAIT_APPROVAL`. The POS makes the session ID. Old frame: `10 03 xx xx`.

```json
{"v":1,"type":"card.tapped","id":"p-000003","session":"S-0001","ts":"2026-11-08T03:01:22Z","data":{"method":"contactless"}}
```

`method` values: `contactless`, `qr`, `chip`.

The controller sends the `ack`:

```json
{"v":1,"type":"ack","id":"c-000003","ref":"p-000003"}
```

**Step 3. The controller waits 500 ms (`CARD_TAP_DELAY`), then sends the price.** Pi state: `WAIT_APPROVAL`. Old frame: `13 00 00 C8 00 01`.

```json
{"v":1,"type":"payment.authorize","id":"c-000004","session":"S-0001","data":{"amount":{"value":200,"currency":"USD"}}}
```

**Step 4. The POS acknowledges.** Old frame: `10 00`.

```json
{"v":1,"type":"ack","id":"p-000004","ref":"c-000004"}
```

**Step 5. The POS reports that the payment is approved.** Pi state: `WAIT_ITEM`. All LEDs flash. The 55 s timer starts. Old frame: `10 05 00 C8`.

```json
{"v":1,"type":"payment.result","id":"p-000005","session":"S-0001","ts":"2026-11-08T03:01:25Z","data":{"status":"approved","amount":{"value":200,"currency":"USD"},"transaction_id":"TX-884213","auth_code":"A1B2C3"}}
```

The controller sends the `ack`:

```json
{"v":1,"type":"ack","id":"c-000005","ref":"p-000005"}
```

**Step 6. The customer pushes button 3.** Pi state: `VENDING`. The relay for item 3 is on for 1.35 s. Old frame: `13 02 00 03`.

```json
{"v":1,"type":"vend.confirm","id":"c-000006","session":"S-0001","data":{"item":3}}
```

**Step 7. The POS acknowledges.** Old frame: `10 00`.

```json
{"v":1,"type":"ack","id":"p-000006","ref":"c-000006"}
```

**Step 8. The relay stops. The controller waits 2 s (`POST_DISPENSE_DELAY`), then closes the session.** Pi state: `IDLE`. Old frame: `13 04`.

```json
{"v":1,"type":"session.end","id":"c-000007","session":"S-0001"}
```

**Step 9. The POS acknowledges and goes back to ready.**

```json
{"v":1,"type":"ack","id":"p-000007","ref":"c-000007"}
```

After step 9, the controller waits for the next `card.tapped`. This is step 2 again, with the next session ID.

### 6.2 Payment rejected

Steps 1 to 4 are the same as in 6.1.

**Step 5. The POS reports that the payment is rejected.** Pi state: stays `WAIT_APPROVAL`. All LEDs turn off. Old frame: `10 06`.

```json
{"v":1,"type":"payment.result","id":"p-000005","session":"S-0001","ts":"2026-11-08T03:01:25Z","data":{"status":"declined","reason":"card_declined"}}
```

**Step 6. 15 s after the last message, the controller closes the session.** Pi state: `IDLE`.

```json
{"v":1,"type":"session.end","id":"c-000006","session":"S-0001"}
```

### 6.3 POS timeout while it waits for the approval

Steps 1 to 4 are the same as in 6.1.

**Step 5. The POS reports a timeout.** Old frame: `10 04`.

```json
{"v":1,"type":"payment.result","id":"p-000005","session":"S-0001","ts":"2026-11-08T03:01:40Z","data":{"status":"timeout"}}
```

**Step 6. The controller closes the session at once.** Pi state: `IDLE`.

```json
{"v":1,"type":"session.end","id":"c-000006","session":"S-0001"}
```

### 6.4 Approved, but the customer does not push a button

Steps 1 to 5 are the same as in 6.1. Pi state: `WAIT_ITEM`.

**Step 6. 55 s pass with no button push (`ITEM_SELECTION_TIMEOUT`).** Pi state: `WAIT_CANCEL_ACK`. All LEDs turn off. Old frame: `13 01`.

```json
{"v":1,"type":"payment.cancel","id":"c-000006","session":"S-0001","data":{"reason":"selection_timeout"}}
```

**Step 7. The POS acknowledges the cancel.** The POS must release or void the approved payment. Old frame: `00`.

```json
{"v":1,"type":"ack","id":"p-000006","ref":"c-000006"}
```

**Step 8. The controller waits 2 s, then closes the session.** Pi state: `IDLE`.

```json
{"v":1,"type":"session.end","id":"c-000007","session":"S-0001"}
```

### 6.5 POS timeout after the approval

Steps 1 to 5 are the same as in 6.1. Pi state: `WAIT_ITEM`.

**Step 6. The POS reports a timeout.** The controller only sets a flag. Pi state: stays `WAIT_ITEM`. Old frame: `10 04`.

```json
{"v":1,"type":"payment.result","id":"p-000006","session":"S-0001","ts":"2026-11-08T03:02:10Z","data":{"status":"timeout"}}
```

**Step 7. The customer pushes button 3 before the 55 s end.** The relay is on for 1.35 s. The controller does **not** send `vend.confirm`. No message is sent. The behavior is the same as today. Make sure that this agrees with the settlement rules of the payment provider.

**Step 8. The relay stops. The controller waits 2 s, then closes the session.** Pi state: `IDLE`.

```json
{"v":1,"type":"session.end","id":"c-000007","session":"S-0001"}
```

If the customer does not push a button, the flow continues as in 6.4 with `payment.cancel` at 55 s.

### 6.6 No tap after startup

**Step 1.** Pi state: `WAIT_CARD_TAP`.

**Step 2. 15 s pass without a message (`NAYAX_TIMEOUT`).** Pi state: `IDLE`.

```json
{"v":1,"type":"session.end","id":"c-000003","session":"S-0000"}
```

There is no session yet. Use `"S-0000"`. The POS ignores the message and sends `ack`.

### 6.7 Test mode

In test mode the controller bypasses the payment device. It sends **no** payment messages. Refer to `docs/technical-specification.md`, section 5.4.

## 7 Message reference

### 7.1 `hello`

Sent once by each device at startup. The `ack` rules in section 4 apply. The protocol has no periodic message. The link is checked only inside a session, with the `ack` of each message.

| `data` field | Type | Description |
|---|---|---|
| `role` | string | `controller` or `pos` |
| `device_id` | string | Pi CPU serial, or POS serial number |
| `sw_version` | string | Software version (`VERSION` in `config.py` for the controller) |
| `protocol` | array of integers | Protocol versions that the device supports |
| `currency` | string | POS only. ISO 4217 code of the POS. The controller must compare it with its own currency. |

If there is no common protocol version, the receiver sends `nack` with `E_VERSION`.

### 7.2 `card.tapped`

| `data` field | Type | Description |
|---|---|---|
| `method` | string | `contactless`, `qr` or `chip` |

The controller accepts the message only in the states `WAIT_CARD_TAP` and `IDLE`. In another state it ignores the message and writes a log line (as today).

### 7.3 `payment.authorize`

| `data` field | Type | Description |
|---|---|---|
| `amount` | money | Price from `ITEM_PRICE` in `config.py` |

### 7.4 `payment.result`

| `data` field | Type | Required | Description |
|---|---|---|---|
| `status` | string | yes | `approved`, `declined` or `timeout` |
| `amount` | money | if `approved` | Approved amount |
| `transaction_id` | string | if `approved` | Transaction ID of the payment provider. Write it in the log. |
| `auth_code` | string | no | Authorization code |
| `reason` | string | if `declined` | `card_declined`, `insufficient_funds`, `card_expired`, `cancelled_by_user` or `other` |

**(new)** The controller must compare `amount.value` with `ITEM_PRICE`. If they are different, it writes `AMOUNT MISMATCH` in the log and sends `payment.cancel`. The current software does not do this check.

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

### 7.8 `log` (new)

The POS sends a diagnostic text. No `ack`. The controller writes the text in the log with the prefix `POS:`.

```json
{"v":1,"type":"log","id":"p-000020","data":{"level":"warn","message":"Acquirer response slow: 4200 ms"}}
```

`level` values: `debug`, `info`, `warn`, `error`.

## 8 Debugging

### 8.1 Log format

The controller writes each line as it was sent or received, **without changes**, in the same style as the current `TX:` and `RX:` log lines. This replaces the hex dump.

```text
2026-11-08 08:31:22.104 TX: {"v":1,"type":"payment.authorize","id":"c-000004",...} | State: WAIT_APPROVAL
2026-11-08 08:31:22.131 RX: {"v":1,"type":"ack","id":"p-000004","ref":"c-000004"} | State: WAIT_APPROVAL
```

- Write the time with milliseconds. The time of the controller can be wrong when there is no network. Use `journalctl` times as a reference.
- Write invalid lines as they are, with the prefix `RX-BAD:`. Do not drop them.
- Never write card data in the log. The protocol has no field for the card number. Do not add one.

Command to read the live log:

```bash
sudo journalctl -u perfume-dispenser -f | grep -E "TX:|RX:|RX-BAD:|POS:"
```

### 8.2 Correlation fields

| Field | Use |
|---|---|
| `id` counter | A gap in the numbers (for example `p-000004` then `p-000006`) shows a lost message. A repeated number shows a retry. |
| `ref` | Connects each `ack` or `nack` to its message. |
| `session` | Collects all messages of one sale. Filter with `grep S-0001`. |
| `transaction_id` | Connects the log to the payment provider report. |

### 8.3 `dbg` object (new)

The controller adds `dbg` to each message that it sends. The POS ignores it.

```json
{"v":1,"type":"vend.confirm","id":"c-000006","session":"S-0001","data":{"item":3},"dbg":{"state":"WAIT_ITEM","uptime_ms":812340,"since_last_rx_ms":4120}}
```

| Key | Description |
|---|---|
| `state` | State of the controller when it sent the message |
| `uptime_ms` | Time since the service started |
| `since_last_rx_ms` | Time since the last message from the POS. A large value before a timeout shows a quiet line. |

Add a parameter `SERIAL_DEBUG_FIELDS` in `config.py` to switch `dbg` on and off. Switch it off if the line length gets near 512 bytes.

### 8.4 Error codes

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

### 8.5 Fault handling

| Condition | Action |
|---|---|
| No `ack` after 3 repeats | Write `ACK TIMEOUT id=<id>` in the log. The state machine continues with its own timers. |
| Message for another `session` | Ignore it. Write `STALE SESSION` in the log. Never start a dispense for an old session. |
| `payment.result` in the wrong state | Ignore it. Write the state in the log (as for the card tap today). |
| Restart of the controller during a session | The POS cancels or voids the open session after the new `hello`. |

### 8.6 Troubleshooting

| Symptom | Possible cause | Action |
|---|---|---|
| No `RX:` lines at all | Wrong port or cable. Wrong baud rate. TX and RX swapped. | Check `/dev/ttyUSB0` or `/dev/ttyACM0`. Run `ls /dev/tty*` with and without the cable. Check the baud rate on both sides. |
| `RX-BAD:` lines with strange characters | Baud rate or data format differs | Set the same baud rate, 8N1, on both sides. |
| `RX-BAD:` lines with cut JSON | The POS does not end the line with `\n`, or the line is longer than 512 bytes | Check the framing on the POS. |
| Repeated `TX:` of the same `id` | The POS does not send `ack`, or the `ack` is lost | Check `ref` in the `ack`. Check the POS log. |
| `nack` with `E_VERSION` | Protocol versions differ | Compare `protocol` in both `hello` messages. |
| `nack` with `E_BUSY` | The POS has an old session open | Send `session.end`. Check the restart behavior of the POS. |
| `STALE SESSION` | A late message from a closed sale | Look for the original session in the log. Check the timers. |
| `AMOUNT MISMATCH` | The POS approved a different amount | Check `ITEM_PRICE` and the POS configuration. |
| Customer paid, no dispense | `payment.result` never arrived or arrived in the wrong state | Search the log for the `session`. Check the state in the `RX:` line. |
| No log lines after the tap | The POS did not send `card.tapped` | Check the POS log for `log` messages. |

### 8.7 Bench test without hardware

Test the software on a computer with a virtual serial pair:

```bash
# Terminal 1: make two linked virtual ports
socat -d -d pty,raw,echo=0 pty,raw,echo=0
# It prints two ports, for example /dev/pts/3 and /dev/pts/4

# Terminal 2: send messages by hand as the POS
printf '{"v":1,"type":"card.tapped","id":"p-000003","session":"S-0001","data":{"method":"contactless"}}\n' > /dev/pts/4

# Terminal 3: read what the controller sends
cat /dev/pts/4
```

Set `TTL_SERIAL_PORT` in `config.py` to `/dev/pts/3` for this test. Keep a set of recorded sessions (the cases in section 6) as text files. A test script can send them line by line.

To record a real session without a script:

```bash
sudo journalctl -u perfume-dispenser --since "10 min ago" | grep -E "TX:|RX:" > session.log
```

## 9 Timing

| Parameter | Value | Source |
|---|---|---|
| Delay from `card.tapped` to `payment.authorize` | 500 ms | `CARD_TAP_DELAY` |
| Item selection timeout | 55 s | `ITEM_SELECTION_TIMEOUT` |
| Dispense time | 1.35 s (set on the portal) | `RELAY_DURATION` |
| Delay before `session.end` after the dispense or the cancel `ack` | 2 s | `POST_DISPENSE_DELAY` |
| Maximum time without a message | 15 s | `NAYAX_TIMEOUT` |
| `ack` timeout | 1 s, 3 repeats | (new) |
## 10 Security notes

- The serial link is a wired, trusted link. Do not connect it to a network.
- The protocol never carries the card number. The POS sends no card data, and the controller never writes it in the log.
- Treat `transaction_id` and `auth_code` as business data. Do not share the logs outside the support team.

## 11 Changes necessary in the software

These changes are not made yet.

| File | Change |
|---|---|
| `perfume_dispenser.py` | Replace `handle_nayax`, `parse_ascii_hex_string`, `get_mdb_frame_length` and `process_mdb_frame` with a line reader and a JSON parser. Replace `send_mdb_frame` and the four `send_*` functions with a function that builds the JSON line and adds `id` and `dbg`. Add the `ack` and retry handling, the `id` memory and the `hello`. |
| `perfume_dispenser.py` | Add `session` storage. Ignore messages for another session. |
| `perfume_dispenser.py` | Add the amount check in `payment.result`. |
| `config.py` | Rename the MDB comments. Add `SERIAL_DEBUG_FIELDS`, `ACK_TIMEOUT_MS`, `ACK_RETRIES` and `CURRENCY`. Set `TTL_BAUD_RATE` to the value that the supplier confirms. |
| `docs/technical-specification.md` | Replace section 3.4 and section 6. Update the state table text where it says "Nayax". |

## 12 Open points for the POS supplier

1. Is the serial port a real RS232 port, or a USB-C serial port? What are the pinout and the voltage levels?
2. Does the POS need a custom Android app to read and write this protocol? Who writes it?
3. Can the POS send `card.tapped` before it knows the amount, and then accept the amount? If it cannot, we change the flow so that the controller sends the price first.
4. Can the POS void or release an approved payment on `payment.cancel`?
5. Which fields can the POS supply in `payment.result` (`transaction_id`, `auth_code`)?
6. Which baud rate and data format does the POS support?
