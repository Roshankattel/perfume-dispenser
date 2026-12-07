# Autostart Guide - Perfume Dispenser System

This guide explains how to set up the Perfume Dispenser System and the USB Video Player to automatically start when your Raspberry Pi boots up.

- **Perfume Dispenser**: Payment and dispensing system (Methods 1–3 below)
- **Video Player**: USB video playback in fullscreen (see Video Player Service section)

For a Raspberry Pi OS Lite (no desktop) install, with the package versions used on the controller, follow [docs/raspberry-pi-lite-installation.md](docs/raspberry-pi-lite-installation.md).

## Method 1: Using systemd Service (Recommended)

The easiest way is to use the provided installation script.

### Quick Installation

1. **Navigate to the project directory**:
   ```bash
   cd ~/perfume-dispenser
   ```

2. **Run the installation script**:
   ```bash
   sudo ./install-service.sh
   ```

   The script will:
   - Detect your project directory
   - Create a systemd service file
   - Enable the service to start on boot
   - Configure it to run as your user

3. **Start the service immediately** (optional):
   ```bash
   sudo systemctl start perfume-dispenser
   ```

### Manual Installation

If you prefer to install manually:

1. **Copy the service file**:
   ```bash
   sudo cp perfume-dispenser.service /etc/systemd/system/
   ```

2. **Edit the service file** to match your setup:
   ```bash
   sudo nano /etc/systemd/system/perfume-dispenser.service
   ```
   
   Update these lines with your actual paths:
   ```ini
   User=pi                                    # Your username
   WorkingDirectory=/home/pi/perfume-dispenser  # Your project path
   ExecStart=/usr/bin/python3 /home/pi/perfume-dispenser/perfume_dispenser.py
   ```

3. **Reload systemd and enable the service**:
   ```bash
   sudo systemctl daemon-reload
   sudo systemctl enable perfume-dispenser.service
   sudo systemctl start perfume-dispenser.service
   ```

### Service Management Commands

```bash
# Check service status
sudo systemctl status perfume-dispenser

# Start the service
sudo systemctl start perfume-dispenser

# Stop the service
sudo systemctl stop perfume-dispenser

# Restart the service
sudo systemctl restart perfume-dispenser

# View live logs
sudo journalctl -u perfume-dispenser -f

# View recent logs
sudo journalctl -u perfume-dispenser -n 50

# Disable autostart (but keep service installed)
sudo systemctl disable perfume-dispenser

# Remove the service completely
sudo systemctl stop perfume-dispenser
sudo systemctl disable perfume-dispenser
sudo rm /etc/systemd/system/perfume-dispenser.service
sudo systemctl daemon-reload
```

## Method 2: Using rc.local (Alternative)

If you prefer a simpler approach without systemd:

1. **Edit rc.local**:
   ```bash
   sudo nano /etc/rc.local
   ```

2. **Add this line before `exit 0`**:
   ```bash
   su - pi -c "cd /home/pi/perfume-dispenser && /usr/bin/python3 perfume_dispenser.py &"
   ```

3. **Make sure the file ends with `exit 0`**

**Note**: This method is less robust than systemd (no automatic restart on failure, harder to manage).

## Method 3: Using crontab @reboot

1. **Edit crontab**:
   ```bash
   crontab -e
   ```

2. **Add this line**:
   ```cron
   @reboot cd /home/pi/perfume-dispenser && /usr/bin/python3 perfume_dispenser.py
   ```

**Note**: This method also doesn't provide automatic restart on failure.

---

## Video Player Service (USB Video Playback)

The video player automatically plays videos from a USB stick in fullscreen, in alphabetical order. After each video it shows one image from `arvella_image`, then one image from `client_image`. It starts on boot, waits for the USB to be connected, and stops immediately if the USB is removed.

### Quick Installation

1. **Navigate to the project directory**:
   ```bash
   cd ~/perfume-dispenser
   ```

2. **Run the installation script**:
   ```bash
   sudo ./install-video-player.sh
   ```

   The script will:
   - Check for a video player (mpv, omxplayer, or vlc)
   - Offer to install mpv if none is found
   - Create and enable the systemd service
   - Optionally start the service immediately

3. **Prepare your USB stick**. These three folders sit in the root of the stick:

   ```text
   USB stick/
   ├── video/
   │   ├── 01-intro.mp4
   │   └── 02-offer.mp4
   ├── arvella_image/
   │   ├── 1.png
   │   ├── 2.png
   │   └── 10.png
   └── client_image/
       ├── 1.png
       ├── 2.png
       └── 10.png
   ```

   - Videos (`.mp4`, `.avi`, `.mov`, `.mkv`, `.m4v`, `.wmv`, `.flv`, `.webm`) play in **alphabetical order**.
   - Images (`.jpg`, `.jpeg`, `.png`, `.bmp`, `.gif`, `.webp`, `.tif`, `.tiff`) play in **numerical order**. `2.png` comes before `10.png`. Each folder loops on its own.
   - After every video, the screen shows the next image from `arvella_image`, then the next image from `client_image`. An empty folder is skipped.
   - Each image stays on screen for the time set on the dispenser hotspot (default 5 seconds).

### Behavior

- **USB connected**: Detects the USB, plays videos from `video` in alphabetical order, and after each video shows the next image from `arvella_image` and then `client_image`
- **USB removed**: Stops playback immediately (no resume)
- **USB reconnected**: Service restarts automatically and waits for USB; when connected, plays again
- **Image time**: Change "Advertisement image duration" on the hotspot page. The player uses the new time on the next image. No service restart is required

### Manual Installation

1. **Install a video player** (if not already installed):
   ```bash
   sudo apt-get update
   sudo apt-get install mpv
   ```

2. **Copy the service file**:
   ```bash
   sudo cp video-player.service /etc/systemd/system/
   ```

3. **Edit the service file** to match your setup:
   ```bash
   sudo nano /etc/systemd/system/video-player.service
   ```
   
   Update the path in `ExecStart`:
   ```ini
   ExecStart=/usr/bin/python3 -u /home/pi/perfume-dispenser/video_player.py
   ```

4. **Reload systemd and enable the service**:
   ```bash
   sudo systemctl daemon-reload
   sudo systemctl enable video-player.service
   sudo systemctl start video-player.service
   ```

### Video Player Service Commands

```bash
# Check service status
sudo systemctl status video-player

# Start the service
sudo systemctl start video-player

# Stop the service
sudo systemctl stop video-player

# Restart the service
sudo systemctl restart video-player

# View live logs
sudo journalctl -u video-player -f

# View recent logs
sudo journalctl -u video-player -n 50

# Disable autostart
sudo systemctl disable video-player
```

### Video Player Troubleshooting

- **No video player found**: Install mpv with `sudo apt-get install mpv`
- **USB not detected**: The stick root must contain a `video` folder. Advertisement images belong in `arvella_image` and `client_image` beside it. Check the mount with `ls /media/pi/`
- **Videos not playing**: Verify video format is supported (.mp4, .avi, .mov, .mkv, etc.)
- **Display issues**: Ensure `DISPLAY=:0` is set if using a desktop environment

---

## Button and Relay Test Service (Electrician Check)

`test_buttons.py` is a standalone hardware check for the five buttons and the five relays. It is meant for a **dedicated test SD card**. The electrician puts that card in the Pi, powers it on, and presses each button. Each press switches on the matching relay and its LED, so wiring faults are found without payment hardware or the main application.

### What it does

- Starts automatically on boot through `test-buttons.service`
- Watches all five button pins. Every press is printed to the log
- A button press switches on its own relay and LED for **1350 milliseconds**, then switches both off
- A press while that relay is already on is ignored
- When the service stops, it forces all five relays and LEDs off

### Button, relay and LED mapping

| Button | Button GPIO (BCM) | Relay | Relay GPIO (BCM) | LED | LED GPIO (BCM) |
|--------|-------------------|-------|------------------|-----|----------------|
| 1 | 13 | 1 | 4 | 1 | 26 |
| 2 | 21 | 2 | 17 | 2 | 20 |
| 3 | 16 | 3 | 27 | 3 | 8 |
| 4 | 7 | 4 | 22 | 4 | 25 |
| 5 | 24 | 5 | 5 | 5 | 23 |

Button N always drives relay N and LED N. LED N turns on at the same moment as relay N and turns off when the relay turns off. Relays and LEDs are switched on with a HIGH signal, the same as the main application.

### Standalone

`test_buttons.py` does not import `config.py` or any other project file. The pins and the 1350 millisecond duration are written inside the file. If the hardware changes, edit `BUTTON_PINS`, `RELAY_PINS`, `LED_PINS` and `RELAY_DURATION_MS` in `test_buttons.py` by hand. Changing the spray duration on the hotspot page has no effect on this tool.

### Warning: do not run it with the main service

`test-buttons.service` and `perfume-dispenser.service` use the same button and relay pins. **Never run both at the same time.** Two programs on one pin gives false presses and relays that switch unexpectedly. Disable the main service on the test SD card before you enable the test service.

### Installation

1. **Disable the main service** (skip this if it was never installed on this card):
   ```bash
   sudo systemctl disable --now perfume-dispenser.service
   ```

2. **Copy the service file**:
   ```bash
   cd ~/perfume-dispenser
   sudo cp test-buttons.service /etc/systemd/system/
   ```

3. **Edit the service file** if the project is not in `/home/pi/perfume-dispenser`:
   ```bash
   sudo nano /etc/systemd/system/test-buttons.service
   ```

   Update `WorkingDirectory` and `ExecStart`:
   ```ini
   WorkingDirectory=/home/pi/perfume-dispenser
   ExecStart=/usr/bin/python3 -u /home/pi/perfume-dispenser/test_buttons.py
   ```

4. **Reload systemd, enable and start the service**:
   ```bash
   sudo systemctl daemon-reload
   sudo systemctl enable test-buttons.service
   sudo systemctl start test-buttons.service
   ```

The service runs as `root`, like the main service. GPIO access works as root on Raspberry Pi OS without extra setup. It starts after the system is ready (`multi-user.target`) and restarts after 5 seconds if the script crashes.

### Shutdown behavior

systemd stops the service with a shutdown signal (`SIGTERM`). The script catches it, switches all five relays and LEDs off, and releases the GPIO pins. A relay or LED is never left on after `systemctl stop`, a reboot, or Ctrl+C.

### Button Test Service Commands

```bash
# Check service status
sudo systemctl status test-buttons

# View live logs (shows each button press and relay on/off)
sudo journalctl -u test-buttons -f

# Stop the service (all relays switch off)
sudo systemctl stop test-buttons

# Disable autostart
sudo systemctl disable test-buttons
```

You can also run it by hand without the service. Stop the service first, then:

```bash
python3 test_buttons.py            # pull-up buttons (connect to GND), default
python3 test_buttons.py pulldown   # pull-down buttons (connect to 3.3V)
python3 test_buttons.py raw        # print raw pin states every second, relays and LEDs stay off
```

### Return to normal operation

```bash
sudo systemctl disable --now test-buttons.service
sudo systemctl enable --now perfume-dispenser.service
```

---

## Troubleshooting

### Service won't start

1. **Check service status**:
   ```bash
   sudo systemctl status perfume-dispenser
   ```

2. **Check logs**:
   ```bash
   sudo journalctl -u perfume-dispenser -n 50
   ```

3. **Common issues**:
   - **Permission errors**: Make sure the user in the service file has access to GPIO
   - **Path errors**: Verify the paths in the service file are correct
   - **Python not found**: Check that Python 3 is at `/usr/bin/python3`
   - **Dependencies missing**: Run `pip3 install -r requirements.txt`

### Service starts but stops immediately

1. **Check if it's a permission issue**:
   ```bash
   sudo journalctl -u perfume-dispenser -n 50
   ```

2. **Try running manually** to see the error:
   ```bash
   python3 perfume_dispenser.py
   ```

3. **Check GPIO permissions**:
   ```bash
   groups  # Should include 'gpio' group
   ```

### Service doesn't start on boot

1. **Verify service is enabled**:
   ```bash
   sudo systemctl is-enabled perfume-dispenser
   ```
   Should output: `enabled`

2. **Check if service file exists**:
   ```bash
   ls -l /etc/systemd/system/perfume-dispenser.service
   ```

3. **Reload systemd**:
   ```bash
   sudo systemctl daemon-reload
   sudo systemctl enable perfume-dispenser
   ```

## Testing Autostart

To test if autostart works:

1. **Enable the service** (if not already):
   ```bash
   sudo systemctl enable perfume-dispenser
   ```

2. **Reboot the Raspberry Pi**:
   ```bash
   sudo reboot
   ```

3. **After reboot, check if service is running**:
   ```bash
   sudo systemctl status perfume-dispenser
   ```

   Should show: `Active: active (running)`

## Recommended: systemd Service

The systemd service method is recommended because it:
- ✅ Automatically restarts if the program crashes
- ✅ Provides better logging with `journalctl`
- ✅ Easy to start/stop/restart
- ✅ Starts after network is ready
- ✅ Standard Linux service management

## Service Configuration Details

The service file (`perfume-dispenser.service`) includes:

- **Restart=always**: Automatically restarts if the program crashes
- **RestartSec=10**: Waits 10 seconds before restarting
- **After=network.target**: Starts after network is available
- **StandardOutput=journal**: Logs output to systemd journal
- **StandardError=journal**: Logs errors to systemd journal

You can modify these settings in `/etc/systemd/system/perfume-dispenser.service` if needed.

---

## Wi-Fi Hotspot QR Code

The dispenser hotspot SSID is `Dispenser-` plus the last 8 hex digits of the Pi serial. The WPA2 password is the value in `config.py` (`12345678`). Generate a QR code from a development machine:

```bash
pip3 install -r wifi-qr/requirements.txt
python3 wifi-qr/generate_wifi_qr.py --serial 10000000abcdef12
```

On Windows, run `wifi-qr\build_windows.bat` to build `generate_wifi_qr.exe`. Double-click the exe, type the Pi serial in the text box, and click Generate. The PNG is saved next to the exe; the window stays open for the next serial. See `wifi-qr/README.md` for details.
