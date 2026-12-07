#!/usr/bin/env python3
"""
Button Hardware Test Script
Tests all 5 button GPIO pins independently of the main application.
Run this to verify wiring and pull-up/pull-down configuration.

Usage:
    python3 test_buttons.py            # Default: pull-up (buttons connect to GND)
    python3 test_buttons.py pulldown   # Pull-down mode (buttons connect to 3.3V)
    python3 test_buttons.py raw        # Show raw pin state every second (no edge detect)

Relays: in the default and "pulldown" modes, pressing button N also switches
relay N on for RELAY_DURATION_MS (1350 ms), then off. Button 1 -> relay 1,
... button 5 -> relay 5. LED N turns on together with relay N and turns off
when the relay turns off. Pressing a button again while its relay is on is
ignored. "raw" mode does not touch the relays or LEDs.

This file is fully standalone: it does not import config.py or any other
project file, so the pin numbers and duration below are fixed copies.
Keep them in sync with config.py by hand if the hardware changes.
"""

import RPi.GPIO as GPIO
import signal
import time
import sys

# ── Button pins (BCM) ─────────────────────────────────────────────────────────
BUTTON_PINS = [13, 21, 16, 7, 24]
BUTTON_NAMES = ["Button 1 (GPIO 13)",
                "Button 2 (GPIO 21)",
                "Button 3 (GPIO 16)",
                "Button 4 (GPIO  7)",
                "Button 5 (GPIO 24)"]

# ── Relay pins (BCM); relay i is driven by button i ───────────────────────────
RELAY_PINS = [4, 17, 27, 22, 5]
RELAY_DURATION_MS = 1350  # relay on-time per press

# ── LED pins (BCM); LED i follows relay i (on and off together) ───────────────
LED_PINS = [26, 20, 8, 25, 23]

DEBOUNCE_MS = 50  # milliseconds

# Time (time.monotonic) at which each relay must switch off; None = relay is off
_relay_off_at = [None] * len(RELAY_PINS)


def fire_relay(idx: int):
    """Switch relay idx and its LED on (HIGH = on, as in perfume_dispenser.py)."""
    if _relay_off_at[idx] is not None:
        return  # already on; ignore repeat presses
    GPIO.output(LED_PINS[idx], GPIO.HIGH)
    GPIO.output(RELAY_PINS[idx], GPIO.HIGH)
    _relay_off_at[idx] = time.monotonic() + RELAY_DURATION_MS / 1000
    print(f"    → Relay {idx + 1} ON  (GPIO {RELAY_PINS[idx]}, "
          f"LED GPIO {LED_PINS[idx]}, {RELAY_DURATION_MS} ms)", flush=True)


def service_relays():
    """Switch off any relay whose on-time has elapsed. Call from the main loop."""
    now = time.monotonic()
    for idx, off_at in enumerate(_relay_off_at):
        if off_at is not None and now >= off_at:
            GPIO.output(RELAY_PINS[idx], GPIO.LOW)
            GPIO.output(LED_PINS[idx], GPIO.LOW)
            _relay_off_at[idx] = None
            print(f"    → Relay {idx + 1} OFF (GPIO {RELAY_PINS[idx]}, "
                  f"LED GPIO {LED_PINS[idx]})", flush=True)


def all_relays_off():
    """Force every relay and LED off."""
    for idx in range(len(RELAY_PINS)):
        for pin in (RELAY_PINS[idx], LED_PINS[idx]):
            try:
                GPIO.output(pin, GPIO.LOW)
            except RuntimeError:
                pass  # pin was never set up as an output (setup failed early)
        _relay_off_at[idx] = None


def setup(mode: str):
    GPIO.setmode(GPIO.BCM)
    GPIO.setwarnings(False)

    if mode == "pulldown":
        pud = GPIO.PUD_DOWN
        trigger_state = GPIO.HIGH
        print("Mode: PULL-DOWN  (buttons should connect pin → 3.3V when pressed)")
    else:
        pud = GPIO.PUD_UP
        trigger_state = GPIO.LOW
        print("Mode: PULL-UP    (buttons should connect pin → GND when pressed)")

    for pin in BUTTON_PINS:
        GPIO.setup(pin, GPIO.IN, pull_up_down=pud)

    # Relays and LEDs: outputs, start OFF (LOW), same as perfume_dispenser.py
    for pin in RELAY_PINS + LED_PINS:
        GPIO.setup(pin, GPIO.OUT)
        GPIO.output(pin, GPIO.LOW)
    print(f"Relay pins (BCM): {RELAY_PINS}  "
          f"(on for {RELAY_DURATION_MS} ms per press)")
    print(f"LED   pins (BCM): {LED_PINS}  (LED N on while relay N is on)")

    return trigger_state


def test_edge_detection(trigger_state: int):
    """Detect button presses using edge detection callbacks."""
    print("\n─── Edge detection mode ─────────────────────────────────────────")
    print("Press any button. Press Ctrl+C to quit.\n")

    edge = GPIO.FALLING if trigger_state == GPIO.LOW else GPIO.RISING

    def make_callback(idx):
        def callback(channel):
            # Read pin again after debounce window to reject noise
            time.sleep(DEBOUNCE_MS / 1000)
            if GPIO.input(channel) == trigger_state:
                print(f"  ✓ PRESSED  → {BUTTON_NAMES[idx]}  (GPIO {channel})",
                      flush=True)
                fire_relay(idx)
        return callback

    release_edge = GPIO.RISING if trigger_state == GPIO.LOW else GPIO.FALLING

    def make_release_callback(idx):
        def callback(channel):
            time.sleep(DEBOUNCE_MS / 1000)
            if GPIO.input(channel) != trigger_state:
                print(f"  ↑ released → {BUTTON_NAMES[idx]}  (GPIO {channel})",
                      flush=True)
        return callback

    for i, pin in enumerate(BUTTON_PINS):
        GPIO.add_event_detect(pin, edge,
                              callback=make_callback(i),
                              bouncetime=DEBOUNCE_MS)
        GPIO.add_event_detect(pin, release_edge,
                              callback=make_release_callback(i),
                              bouncetime=DEBOUNCE_MS)

    try:
        while True:
            service_relays()
            time.sleep(0.01)
    except KeyboardInterrupt:
        pass


def test_polling(trigger_state: int):
    """Poll all pins in a tight loop and print state changes."""
    print("\n─── Polling mode ────────────────────────────────────────────────")
    print("Press any button. Press Ctrl+C to quit.\n")

    prev_states = [GPIO.input(p) for p in BUTTON_PINS]
    last_change = [0.0] * len(BUTTON_PINS)

    # Print initial state
    print("Initial pin states:")
    for i, pin in enumerate(BUTTON_PINS):
        state = GPIO.input(pin)
        label = "PRESSED" if state == trigger_state else "released"
        print(f"  {BUTTON_NAMES[i]:30s} → {state}  ({label})")
    print()

    try:
        while True:
            now = time.time()
            for i, pin in enumerate(BUTTON_PINS):
                state = GPIO.input(pin)
                if state != prev_states[i] and (now - last_change[i]) > DEBOUNCE_MS / 1000:
                    last_change[i] = now
                    if state == trigger_state:
                        print(f"  ✓ PRESSED  → {BUTTON_NAMES[i]}  (raw={state})",
                              flush=True)
                        fire_relay(i)
                    else:
                        print(f"  ↑ released → {BUTTON_NAMES[i]}  (raw={state})",
                              flush=True)
                    prev_states[i] = state
            service_relays()
            time.sleep(0.005)
    except KeyboardInterrupt:
        pass


def test_raw_snapshot():
    """Print a snapshot of all pin readings every second (no pull resistor assumed)."""
    print("\n─── Raw snapshot mode (prints every second) ─────────────────────")
    print("GPIO BCM | Name                           | Raw value")
    print("-" * 56)
    print("Press Ctrl+C to quit.\n")

    # Try both pull-up and pull-down and show both readings
    GPIO.setmode(GPIO.BCM)
    GPIO.setwarnings(False)

    try:
        while True:
            row = []
            for i, pin in enumerate(BUTTON_PINS):
                # Read with pull-up
                GPIO.setup(pin, GPIO.IN, pull_up_down=GPIO.PUD_UP)
                val_up = GPIO.input(pin)
                # Read with pull-down
                GPIO.setup(pin, GPIO.IN, pull_up_down=GPIO.PUD_DOWN)
                val_dn = GPIO.input(pin)
                row.append((pin, BUTTON_NAMES[i], val_up, val_dn))

            print(f"\n[{time.strftime('%H:%M:%S')}]")
            print(f"  {'GPIO':>5}  {'Name':<30}  PUD_UP  PUD_DOWN")
            for pin, name, vu, vd in row:
                note = ""
                if vu == 0:
                    note = "  ← likely pressed (active LOW)"
                elif vd == 1:
                    note = "  ← likely pressed (active HIGH)"
                print(f"  {pin:>5}  {name:<30}  {vu}       {vd}{note}")

            time.sleep(1)
    except KeyboardInterrupt:
        pass


def main():
    mode = sys.argv[1].lower() if len(sys.argv) > 1 else "pullup"

    print("=" * 58)
    print("  Perfume Dispenser — Button Hardware Test")
    print("=" * 58)
    print(f"Button pins (BCM): {BUTTON_PINS}")
    print(f"Relay  pins (BCM): {RELAY_PINS}  (button N -> relay N)")
    print(f"LED    pins (BCM): {LED_PINS}  (LED N follows relay N)")
    print()

    # systemd stops the service with SIGTERM. Turn it into KeyboardInterrupt so
    # the finally block below runs and every relay is forced off.
    def _on_sigterm(signum, frame):
        raise KeyboardInterrupt

    signal.signal(signal.SIGTERM, _on_sigterm)

    try:
        if mode == "raw":
            test_raw_snapshot()
        else:
            trigger_state = setup(mode)
            test_polling(trigger_state)
    finally:
        if mode != "raw":
            all_relays_off()  # never leave a relay or LED on at exit
        GPIO.cleanup()
        print("\nGPIO cleaned up. Bye!")


if __name__ == "__main__":
    main()
