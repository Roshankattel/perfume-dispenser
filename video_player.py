#!/usr/bin/env python3
"""
USB Video Player for Raspberry Pi
Plays videos from a USB stick in alphabetical order. After each video, shows
one image from arvella_image and one from client_image, each for the duration
set in config.py (IMAGE_DISPLAY_SECONDS).
"""

import json
import os
import re
import select
import signal
import socket
import sys
import time
import subprocess
import glob

# Force unbuffered output for systemd logging
sys.stdout = sys.__stdout__
sys.stderr = sys.__stderr__

# Configuration
USB_MOUNT_POINTS = ['/media/pi', '/media', '/mnt/usb', '/mnt']
AUTO_MOUNT_ROOT = '/media/usb-video'
VIDEO_FOLDER_NAME = 'video'
ARVELLA_IMAGE_FOLDER = 'arvella_image'
CLIENT_IMAGE_FOLDER = 'client_image'
VIDEO_EXTENSIONS = frozenset(('.mp4', '.avi', '.mov', '.mkv', '.m4v', '.wmv', '.flv', '.webm'))
IMAGE_EXTENSIONS = frozenset(('.jpg', '.jpeg', '.png', '.bmp', '.gif', '.webp', '.tif', '.tiff'))
CHECK_INTERVAL = 5       # Seconds between USB-present checks
MAX_WAIT_TIME = 300      # Max seconds to wait for USB on startup
MPV_SOCKET = '/tmp/perfume-mpv.sock'
# mpv's DRM output holds a few finished frames and shows one only when newer
# frames push it out. A single still frame therefore stays hidden, so repeat
# each still at 10 fps. %len% quoting keeps the comma inside the filter.
_STILL_VF = 'lavfi=[loop=loop=-1:size=1,fps=10]'
STILL_OPTIONS = f'image-display-duration=inf,vf=%{len(_STILL_VF)}%{_STILL_VF}'
_CONFIG_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'config.py')
_CONFIG_INT = re.compile(r'^([A-Z][A-Z0-9_]*)\s*=\s*(\d+)', re.M)
_NUMBER = re.compile(r'(\d+)')

# Set when a stick is found, so removal can be detected without touching a dead mount.
current_usb = {'mount': None, 'device': None}

# Watchdog — how long to let the player run before assuming it is frozen.
# Set to total playlist duration + this buffer. Restart is silent and seamless.
WATCHDOG_BUFFER_SECONDS = 120   # 2-minute grace period on top of expected duration
IMAGE_WATCHDOG_BUFFER = 30      # Extra seconds before a stuck image is skipped
DEFAULT_VIDEO_DURATION  = 600   # Fallback if ffprobe is unavailable (10 min)
_duration_cache = {}
_image_seconds = {'mtime': None, 'value': 5}


def run_as_root(args):
    """Run mount or umount. Use sudo when the service is not root."""
    if os.geteuid() != 0:
        args = ['sudo', '-n', *args]
    return subprocess.run(args, capture_output=True, text=True, timeout=20)


def has_video_folder(mount_path):
    video_path = os.path.join(mount_path, VIDEO_FOLDER_NAME)
    return os.path.isdir(video_path)


def findmnt_target(device):
    try:
        result = subprocess.run(
            ['findmnt', '-n', '-o', 'TARGET', device],
            capture_output=True, text=True, timeout=2
        )
        target = result.stdout.strip()
        if result.returncode == 0 and target:
            return target
    except (subprocess.TimeoutExpired, FileNotFoundError):
        pass
    return None


def device_path(node):
    path = node.get('path') or ''
    if path.startswith('/dev/'):
        return path
    name = node.get('name') or ''
    if name.startswith('/dev/'):
        return name
    if name:
        return '/dev/' + name
    return ''


def usb_partitions():
    """Partitions on USB disks. The Pi SD card (mmcblk) is ignored."""
    try:
        result = subprocess.run(
            ['lsblk', '-J', '-o', 'NAME,PATH,TYPE,TRAN,MOUNTPOINT'],
            capture_output=True, text=True, timeout=5
        )
        devices = json.loads(result.stdout).get('blockdevices', [])
    except (subprocess.TimeoutExpired, FileNotFoundError, json.JSONDecodeError, OSError):
        devices = []

    found = []
    for disk in devices:
        path = device_path(disk)
        tran = disk.get('tran') or ''
        if disk.get('type') != 'disk':
            continue
        if path.startswith('/dev/mmcblk'):
            continue
        if tran != 'usb' and not path.startswith('/dev/sd'):
            continue
        children = [child for child in (disk.get('children') or []) if child.get('type') == 'part']
        for child in children:
            child_path = device_path(child)
            if child_path:
                child = dict(child)
                child['path'] = child_path
                found.append(child)
        # A filesystem directly on the disk, with no partition table.
        if not children and path:
            disk = dict(disk)
            disk['path'] = path
            found.append(disk)

    if found:
        return found

    return [{'path': device, 'mountpoint': None} for device in sorted(glob.glob('/dev/sd*[0-9]'))]


def mount_partition(device):
    """Mount an unmounted USB partition under /media/usb-video."""
    existing = findmnt_target(device)
    if existing:
        return existing

    mount_path = os.path.join(AUTO_MOUNT_ROOT, os.path.basename(device))
    if not os.path.isdir(mount_path):
        try:
            if os.geteuid() == 0:
                os.makedirs(mount_path, exist_ok=True)
            else:
                made = run_as_root(['mkdir', '-p', mount_path])
                if made.returncode != 0:
                    detail = (made.stderr or made.stdout).strip()
                    print(f"Could not create {mount_path}: {detail}", flush=True)
                    return None
        except (OSError, subprocess.TimeoutExpired, FileNotFoundError) as exc:
            print(f"Could not create {mount_path}: {exc}", flush=True)
            return None

    if os.path.ismount(mount_path):
        return mount_path

    print(f"Mounting {device} at {mount_path}", flush=True)
    try:
        result = run_as_root(['mount', device, mount_path])
    except (subprocess.TimeoutExpired, FileNotFoundError) as exc:
        print(f"Could not mount {device}: {exc}", flush=True)
        return None

    if result.returncode != 0:
        detail = (result.stderr or result.stdout).strip()
        print(f"Could not mount {device}: {detail}", flush=True)
        return None
    return mount_path


def remember_usb(mount_path, device):
    current_usb['mount'] = mount_path
    current_usb['device'] = device
    return mount_path


def find_usb_mount_point():
    """Find a USB stick that contains a video folder, mounting it if needed."""
    for part in usb_partitions():
        device = part.get('path')
        if not device:
            continue
        mount_path = part.get('mountpoint') or findmnt_target(device)
        if not mount_path:
            mount_path = mount_partition(device)
        if mount_path and has_video_folder(mount_path):
            return remember_usb(mount_path, device)

    # Desktop automount uses /media/<user>/<label>, two levels under /media.
    for mount_base in USB_MOUNT_POINTS:
        if not os.path.isdir(mount_base):
            continue
        try:
            candidates = [os.path.join(mount_base, item) for item in os.listdir(mount_base)]
        except PermissionError:
            continue
        deeper = []
        for mount_path in candidates:
            if has_video_folder(mount_path):
                return remember_usb(mount_path, findmnt_target_source(mount_path))
            if os.path.isdir(mount_path):
                try:
                    deeper.extend(
                        os.path.join(mount_path, item) for item in os.listdir(mount_path)
                    )
                except PermissionError:
                    continue
        for mount_path in deeper:
            if has_video_folder(mount_path):
                return remember_usb(mount_path, findmnt_target_source(mount_path))

    return None


def findmnt_target_source(mount_path):
    try:
        result = subprocess.run(
            ['findmnt', '-n', '-o', 'SOURCE', mount_path],
            capture_output=True, text=True, timeout=2
        )
        source = result.stdout.strip()
        if result.returncode == 0 and source.startswith('/dev/'):
            return source
    except (subprocess.TimeoutExpired, FileNotFoundError):
        pass
    return None


def _natural_key(path):
    """Sort key: the first number in the name, then the name. Unnumbered names are last."""
    name = os.path.basename(path).lower()
    match = _NUMBER.search(name)
    if match:
        return (0, int(match.group(1)), name)
    return (1, 0, name)


def list_files(folder, extensions, numeric):
    """Top-level files in folder whose extension is in the set. Dotfiles are skipped."""
    if not os.path.isdir(folder):
        return []
    found = []
    try:
        with os.scandir(folder) as entries:
            for entry in entries:
                name = entry.name
                if name.startswith('.'):
                    continue
                dot = name.rfind('.')
                if dot < 0 or name[dot:].lower() not in extensions:
                    continue
                try:
                    if not entry.is_file(follow_symlinks=False):
                        continue
                except OSError:
                    continue
                found.append(entry.path)
    except OSError as exc:
        print(f"Cannot read {folder}: {exc}", flush=True)
        return []
    found.sort(key=_natural_key if numeric else lambda path: os.path.basename(path).lower())
    return found


def find_video_files(usb_path):
    """Find all video files in the video folder on USB."""
    video_folder = os.path.join(usb_path, VIDEO_FOLDER_NAME)

    if not os.path.exists(video_folder):
        print(f"Video folder '{VIDEO_FOLDER_NAME}' not found in {usb_path}")
        return []

    if not os.path.isdir(video_folder):
        print(f"'{VIDEO_FOLDER_NAME}' exists but is not a directory")
        return []

    return list_files(video_folder, VIDEO_EXTENSIONS, numeric=False)


def find_image_files(usb_path, folder_name):
    """Images in numerical order. An empty or missing folder yields an empty list."""
    folder = os.path.join(usb_path, folder_name)
    files = list_files(folder, IMAGE_EXTENSIONS, numeric=True)
    if files:
        print(f"{folder_name}: {len(files)} image(s) in numerical order", flush=True)
    else:
        print(f"{folder_name}: no images, that advertisement is skipped", flush=True)
    return files


def next_image(paths, index):
    """Return (path, wrapped_index). path is None when the folder has no images."""
    count = len(paths)
    if count == 0:
        return None, 0
    if index >= count or index < 0:
        index = 0
    path = paths[index]
    index += 1
    if index == count:
        index = 0
    return path, index


def image_display_seconds():
    """
    Seconds from config.py. The file is re-read only when its mtime changes,
    so a portal save applies on the next video without restarting this service.
    """
    try:
        mtime = os.stat(_CONFIG_PATH).st_mtime_ns
    except OSError:
        return _image_seconds['value']
    if mtime == _image_seconds['mtime']:
        return _image_seconds['value']
    _image_seconds['mtime'] = mtime
    try:
        with open(_CONFIG_PATH) as handle:
            values = dict(_CONFIG_INT.findall(handle.read()))
    except OSError:
        return _image_seconds['value']
    seconds = int(values.get('IMAGE_DISPLAY_SECONDS', _image_seconds['value']))
    low = int(values.get('IMAGE_DISPLAY_MIN', 1))
    high = int(values.get('IMAGE_DISPLAY_MAX', 120))
    if low > high:
        low, high = 1, 120
    if seconds < low:
        seconds = low
    elif seconds > high:
        seconds = high
    _image_seconds['value'] = seconds
    return seconds


def wait_for_usb():
    """Wait for USB stick to be mounted"""
    print("=" * 50, flush=True)
    print("USB Video Player - Waiting for USB stick...", flush=True)
    print("=" * 50, flush=True)
    
    start_time = time.time()
    
    while True:
        usb_path = find_usb_mount_point()
        
        if usb_path:
            print(f"USB stick detected at: {usb_path}", flush=True)
            return usb_path
        
        elapsed = time.time() - start_time
        if elapsed > MAX_WAIT_TIME:
            print(f"Timeout: USB stick not detected after {MAX_WAIT_TIME} seconds", flush=True)
            return None
        
        print(f"Waiting for USB stick... (checked for {elapsed:.0f}s)", flush=True)
        time.sleep(CHECK_INTERVAL)


def check_video_player():
    """Check if a video player is available"""
    players = ['mpv', 'omxplayer', 'vlc']
    
    for player in players:
        try:
            result = subprocess.run(['which', player], 
                                  capture_output=True, 
                                  timeout=2)
            if result.returncode == 0:
                return player
        except (subprocess.TimeoutExpired, FileNotFoundError):
            continue
    
    return None


def verify_videos_exist(video_files):
    """Verify that video files still exist"""
    return [v for v in video_files if os.path.exists(v)]


def get_video_duration(video_path):
    """Return video duration in seconds via ffprobe, or DEFAULT_VIDEO_DURATION if unavailable."""
    cached = _duration_cache.get(video_path)
    if cached is not None:
        return cached
    dur = DEFAULT_VIDEO_DURATION
    try:
        result = subprocess.run(
            ['ffprobe', '-v', 'quiet', '-show_entries', 'format=duration',
             '-of', 'csv=p=0', video_path],
            capture_output=True, text=True, timeout=15
        )
        if result.returncode == 0 and result.stdout.strip():
            dur = float(result.stdout.strip())
    except (OSError, ValueError, subprocess.TimeoutExpired, subprocess.SubprocessError):
        pass
    _duration_cache[video_path] = dur
    return dur


def get_total_playlist_duration(video_files):
    """Probe each video and return the summed duration for watchdog calculation."""
    print("Probing video durations for watchdog timer...", flush=True)
    total = 0
    for video in video_files:
        dur = get_video_duration(video)
        total += dur
        print(f"  {os.path.basename(video)}: {dur:.0f}s ({dur / 60:.1f} min)", flush=True)
    print(f"Total playlist: {total:.0f}s ({total / 60:.1f} min) — "
          f"watchdog fires at {(total + WATCHDOG_BUFFER_SECONDS):.0f}s", flush=True)
    return total


def usb_present(usb_path):
    """False when the device node is gone. Avoids stating a dead mount first."""
    device = current_usb.get('device')
    if device and not os.path.exists(device):
        return False
    return os.path.isdir(usb_path)


def release_usb_mount(usb_path):
    print("USB removed - stopping video immediately.", flush=True)
    if usb_path.startswith(AUTO_MOUNT_ROOT + os.sep):
        try:
            run_as_root(['umount', '-l', usb_path])
        except (subprocess.TimeoutExpired, FileNotFoundError):
            pass


def exit_usb_removed(usb_path):
    release_usb_mount(usb_path)
    sys.exit(0)


def run_with_usb_monitor(proc, usb_path, watchdog_timeout=None):
    """
    Poll a Popen process every 2 seconds.
    - USB removed  → kill player, sys.exit(0)
    - watchdog_timeout exceeded → kill player, return 'watchdog'  (caller restarts)
    - Process exits normally    → return its exit code
    """
    start = time.time()
    while True:
        ret = proc.poll()
        if ret is not None:
            return ret

        if not usb_present(usb_path):
            release_usb_mount(usb_path)
            proc.terminate()
            try:
                proc.wait(timeout=5)
            except subprocess.TimeoutExpired:
                proc.kill()
            sys.exit(0)

        if watchdog_timeout is not None:
            elapsed = time.time() - start
            if elapsed > watchdog_timeout:
                print(f"Watchdog: player has been running {elapsed:.0f}s "
                      f"(limit {watchdog_timeout:.0f}s) — appears stuck, restarting...",
                      flush=True)
                proc.terminate()
                try:
                    proc.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    proc.kill()
                return 'watchdog'

        time.sleep(2)


class MpvSession:
    """
    One mpv process for the whole USB session. The display pipeline stays up
    between files, so a video can cut to an advertisement without starting
    mpv again.
    """

    def __init__(self):
        self.proc = None
        self.sock = None
        self._buf = bytearray()
        # Last measured loadfile → first-frame delay, per kind ('image' / 'video').
        self.lag = {}
        self._cold = True

    @property
    def alive(self):
        return self.proc is not None and self.proc.poll() is None and self.sock is not None

    def start(self):
        self.close()
        cmd = [
            'mpv',
            '--no-config',
            '--idle=yes',
            '--force-window=immediate',
            '--fullscreen',
            '--no-audio',
            '--no-osc',
            '--osd-level=0',
            '--no-input-default-bindings',
            '--cursor-autohide=always',
            '--hwdec=auto',
            '--demuxer-readahead-secs=5',
            '--keep-open=no',
            '--really-quiet',
            # Stills stay up until the next loadfile. Python times each
            # advertisement. mpv's own image timer is not reset between two
            # stills, so the second image was being skipped.
            '--image-display-duration=inf',
            '--input-ipc-server=' + MPV_SOCKET,
        ]
        self.proc = subprocess.Popen(
            cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL
        )
        self._buf = bytearray()
        deadline = time.monotonic() + 5
        while time.monotonic() < deadline:
            if self.proc.poll() is not None:
                self.close()
                raise RuntimeError('mpv exited during startup')
            try:
                sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
                sock.connect(MPV_SOCKET)
            except OSError:
                time.sleep(0.05)
                continue
            self.sock = sock
            self._cold = True   # first frame also includes window creation
            print('Starting mpv', flush=True)
            return
        self.close()
        raise RuntimeError('mpv IPC socket was not created')

    def close(self):
        sock, self.sock = self.sock, None
        proc, self.proc = self.proc, None
        self._buf = bytearray()
        if sock is not None:
            if proc is not None and proc.poll() is None:
                try:
                    sock.sendall(b'{"command":["quit"]}\n')
                except OSError:
                    pass
            try:
                sock.close()
            except OSError:
                pass
        if proc is not None and proc.poll() is None:
            proc.terminate()
            try:
                proc.wait(timeout=3)
            except subprocess.TimeoutExpired:
                proc.kill()
                try:
                    proc.wait(timeout=3)
                except subprocess.TimeoutExpired:
                    pass
        try:
            os.remove(MPV_SOCKET)
        except OSError:
            pass

    def _send(self, command):
        payload = json.dumps({'command': command}, separators=(',', ':')).encode() + b'\n'
        self.sock.sendall(payload)

    def _read_event(self, timeout):
        deadline = time.monotonic() + timeout
        while True:
            nl = self._buf.find(b'\n')
            if nl >= 0:
                line = bytes(self._buf[:nl])
                del self._buf[:nl + 1]
                if not line:
                    continue
                try:
                    return json.loads(line)
                except json.JSONDecodeError:
                    continue
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                return None
            ready, _, _ = select.select([self.sock], [], [], remaining)
            if not ready:
                return None
            try:
                chunk = self.sock.recv(65536)
            except OSError:
                return {'event': 'ipc-dead'}
            if not chunk:
                return {'event': 'ipc-dead'}
            self._buf.extend(chunk)

    def _stop_stuck(self):
        if self.proc is not None and self.proc.poll() is None:
            self.proc.terminate()
            try:
                self.proc.wait(timeout=3)
            except subprocess.TimeoutExpired:
                self.proc.kill()

    def play_one(self, path, usb_path, watchdog_s, image_seconds=None, next_kind=None, label=None):
        """Play one file. Returns eof, error, watchdog, dead, or usb.

        A still is timed from playback-restart, when its first frame is on
        screen. It stays up until the next file's first frame appears, so it
        ends early by that file's measured switch delay (decode time grows
        when the Pi throttles).
        """
        sent = time.monotonic()
        try:
            if image_seconds is not None:
                self._send(['loadfile', path, 'replace', -1, STILL_OPTIONS])
            else:
                self._send(['loadfile', path, 'replace'])
        except OSError:
            return 'dead'

        started = False
        loaded = False
        reloaded = False
        shown_at = None
        hold = None
        if image_seconds is not None:
            hold = float(image_seconds)
            hold -= min(self.lag.get(next_kind, 0.0), hold / 2)
        deadline = sent + watchdog_s
        while True:
            now = time.monotonic()
            if hold is not None and shown_at is not None and now - shown_at >= hold:
                return 'eof'
            if now >= deadline:
                print(f"Watchdog: {os.path.basename(path)} appears stuck, skipping ahead...",
                      flush=True)
                self._stop_stuck()
                return 'watchdog'
            if not usb_present(usb_path):
                return 'usb'
            if self.proc.poll() is not None:
                return 'dead'
            wait = min(0.2, deadline - now)
            if hold is not None and shown_at is not None:
                wait = min(wait, hold - (now - shown_at))
            event = self._read_event(max(0.0, wait))
            if not event:
                continue
            kind = event.get('event')
            if kind == 'ipc-dead':
                return 'dead'
            if kind == 'start-file':
                started = True
                continue
            if kind == 'file-loaded':
                started = True
                loaded = True
                continue
            if kind == 'playback-restart':
                # Only the restart after this file loaded is its first frame.
                # An earlier one still belongs to the previous picture.
                if loaded and shown_at is None:
                    shown_at = time.monotonic()
                    if label:
                        print(label, flush=True)
                    if self._cold:
                        self._cold = False
                    else:
                        self.lag['image' if image_seconds is not None else 'video'] = shown_at - sent
                continue
            if kind != 'end-file':
                continue
            reason = event.get('reason')
            # A replace ends the previous file before the new one starts.
            if not started or reason == 'redirect':
                continue
            if reason == 'error':
                print(f"Could not play {os.path.basename(path)}", flush=True)
                return 'error'
            if reason == 'quit':
                return 'dead'
            if hold is not None and shown_at is None and not reloaded:
                # Dropped before a frame was shown. Load it again, once.
                reloaded = True
                started = False
                loaded = False
                try:
                    self._send(['loadfile', path, 'replace', -1, STILL_OPTIONS])
                except OSError:
                    return 'dead'
                continue
            if hold is not None:
                continue
            return 'eof'


def play_subprocess_file(player_cmd, path, usb_path, watchdog_s, image_seconds):
    if player_cmd == 'omxplayer' and image_seconds is not None:
        if not play_subprocess_file._noted:
            print("Install mpv to show advertisement images", flush=True)
            play_subprocess_file._noted = True
        return 'eof'
    if player_cmd == 'vlc':
        cmd = [
            'vlc', '--intf', 'dummy', '--fullscreen', '--play-and-exit', '--no-audio',
            '--no-video-title-show', '--no-osd', '--no-qt-system-tray',
            '--no-qt-error-dialogs', '--file-caching=5000', '--no-stats',
        ]
        if image_seconds is not None:
            cmd.append(f'--image-duration={int(image_seconds)}')
        cmd.append(path)
    else:
        cmd = ['omxplayer', '-b', '--no-osd', path]
    proc = subprocess.Popen(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    result = run_with_usb_monitor(proc, usb_path, watchdog_timeout=watchdog_s)
    if result == 'watchdog':
        return 'watchdog'
    if isinstance(result, int) and result != 0:
        print(f"Could not play {os.path.basename(path)}", flush=True)
        return 'error'
    return 'eof'


play_subprocess_file._noted = False


def show_file(session, player_cmd, path, usb_path, watchdog_s, image_seconds=None,
              next_kind=None, label=None):
    """Play one file, restarting a dead mpv at most once. USB removal exits."""
    retries = 0
    while True:
        if session is not None:
            try:
                if not session.alive:
                    session.start()
                status = session.play_one(
                    path, usb_path, watchdog_s, image_seconds, next_kind, label)
            except Exception as exc:
                print(f"mpv error: {exc}", flush=True)
                status = 'dead'
        else:
            if label:
                print(label, flush=True)
            status = play_subprocess_file(
                player_cmd, path, usb_path, watchdog_s, image_seconds
            )
        if status == 'usb':
            exit_usb_removed(usb_path)
        if status != 'dead':
            if status == 'watchdog' and session is not None:
                session.close()
            return status
        retries += 1
        if session is not None:
            session.close()
        if retries >= 2:
            return 'error'
        print("Player stopped, restarting...", flush=True)
        time.sleep(2)


def play_with_advertisements(video_files, player_cmd, usb_path, arvella, client):
    """After every video: next arvella_image, then next client_image."""
    cycles = [
        {'folder': ARVELLA_IMAGE_FOLDER, 'paths': arvella, 'index': 0},
        {'folder': CLIENT_IMAGE_FOLDER, 'paths': client, 'index': 0},
    ]
    session = MpvSession() if player_cmd == 'mpv' else None
    # ffprobe now, so it never runs while an image waits for the next video.
    for video in video_files:
        get_video_duration(video)
    try:
        while True:
            valid = verify_videos_exist(video_files)
            if not valid:
                print("Videos no longer accessible.", flush=True)
                sys.exit(0)
            for video in valid:
                if not usb_present(usb_path):
                    exit_usb_removed(usb_path)
                print(f"Playing: {os.path.basename(video)}", flush=True)
                show_file(
                    session, player_cmd, video, usb_path,
                    get_video_duration(video) + WATCHDOG_BUFFER_SECONDS,
                )
                for pos, cycle in enumerate(cycles):
                    if not usb_present(usb_path):
                        exit_usb_removed(usb_path)
                    path, index = next_image(cycle['paths'], cycle['index'])
                    if path is None:
                        continue
                    cycle['index'] = index
                    if player_cmd == 'omxplayer':
                        if not play_subprocess_file._noted:
                            print("Install mpv to show advertisement images", flush=True)
                            play_subprocess_file._noted = True
                        continue
                    if not os.path.isfile(path):
                        print(f"Missing {cycle['folder']} image: {os.path.basename(path)}",
                              flush=True)
                        continue
                    seconds = image_display_seconds()
                    following = any(c['paths'] for c in cycles[pos + 1:])
                    show_file(
                        session, player_cmd, path, usb_path,
                        seconds + IMAGE_WATCHDOG_BUFFER, seconds,
                        'image' if following else 'video',
                        f"Advertisement ({cycle['folder']}): "
                        f"{os.path.basename(path)} ({seconds}s)",
                    )
            print("Playlist finished, looping...", flush=True)
    finally:
        if session is not None:
            session.close()


def play_videos(video_files, player_cmd, usb_path):
    """Play videos in a loop. Insert advertisements when image folders have files."""
    if not video_files:
        print("No video files found!", flush=True)
        return False

    print(f"Found {len(video_files)} video file(s):", flush=True)
    for i, video in enumerate(video_files, 1):
        print(f"  {i}. {os.path.basename(video)}", flush=True)
    print("=" * 50, flush=True)

    arvella = find_image_files(usb_path, ARVELLA_IMAGE_FOLDER)
    client = find_image_files(usb_path, CLIENT_IMAGE_FOLDER)

    print(f"Starting video playback with {player_cmd}...", flush=True)
    print("=" * 50, flush=True)

    try:
        if arvella or client:
            play_with_advertisements(video_files, player_cmd, usb_path, arvella, client)
            return True

        if player_cmd == 'mpv':
            # Single mpv process plays the entire playlist; watchdog restarts if frozen
            total_duration = get_total_playlist_duration(video_files)
            watchdog_timeout = total_duration + WATCHDOG_BUFFER_SECONDS
            while True:
                valid_videos = verify_videos_exist(video_files)
                if not valid_videos:
                    print("Videos no longer accessible.", flush=True)
                    sys.exit(0)
                cmd = ['mpv', '--fullscreen', '--loop-playlist=inf', '--no-audio',
                       '--no-input-default-bindings', '--really-quiet',
                       '--osd-level=0'] + valid_videos
                print(f"Starting mpv playlist ({len(valid_videos)} video(s), "
                      f"watchdog: {watchdog_timeout:.0f}s)...", flush=True)
                proc = subprocess.Popen(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
                run_with_usb_monitor(proc, usb_path, watchdog_timeout=watchdog_timeout)
                print("Restarting mpv (exited or watchdog)...", flush=True)
                time.sleep(2)

        elif player_cmd == 'vlc':
            # Single VLC process — one window, no gaps between videos.
            # Watchdog kills and restarts VLC if it freezes on a specific video.
            total_duration = get_total_playlist_duration(video_files)
            watchdog_timeout = total_duration + WATCHDOG_BUFFER_SECONDS
            while True:
                valid_videos = verify_videos_exist(video_files)
                if not valid_videos:
                    print("Videos no longer accessible.", flush=True)
                    sys.exit(0)
                cmd = ['vlc', '--fullscreen', '--loop', '--no-audio',
                       '--no-video-title-show', '--no-osd',
                       '--no-qt-system-tray', '--no-qt-error-dialogs',
                       '--file-caching=5000',   # 5-second read buffer from USB
                       '--no-stats'] + valid_videos
                print(f"Starting VLC playlist ({len(valid_videos)} video(s), "
                      f"watchdog: {watchdog_timeout:.0f}s)...", flush=True)
                proc = subprocess.Popen(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
                run_with_usb_monitor(proc, usb_path, watchdog_timeout=watchdog_timeout)
                print("Restarting VLC (exited or watchdog)...", flush=True)
                time.sleep(2)

        elif player_cmd == 'omxplayer':
            # omxplayer cannot play playlists — spawn per video.
            # xsetroot paints the desktop black to hide the gap between clips.
            try:
                subprocess.run(['xsetroot', '-solid', 'black'],
                               capture_output=True, timeout=2)
            except (FileNotFoundError, subprocess.TimeoutExpired):
                pass
            while True:
                valid_videos = verify_videos_exist(video_files)
                if not valid_videos:
                    print("Videos no longer accessible.", flush=True)
                    sys.exit(0)
                for video in valid_videos:
                    if not usb_present(usb_path):
                        exit_usb_removed(usb_path)
                    dur = get_video_duration(video)
                    watchdog_timeout = dur + WATCHDOG_BUFFER_SECONDS
                    print(f"Playing: {os.path.basename(video)} "
                          f"(watchdog: {watchdog_timeout:.0f}s)", flush=True)
                    proc = subprocess.Popen(
                        ['omxplayer', '-b', '--no-osd', video],
                        stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL
                    )
                    run_with_usb_monitor(proc, usb_path, watchdog_timeout=watchdog_timeout)
                print("Playlist finished, looping...", flush=True)

        else:
            print(f"Unknown player: {player_cmd}", flush=True)
            return False

    except KeyboardInterrupt:
        print("\nStopping video playback...", flush=True)
        return True
    except SystemExit:
        raise
    except Exception as e:
        print(f"Error during playback: {e}", flush=True)
        import traceback
        traceback.print_exc()
        return False


def main():
    """Main entry point"""
    signal.signal(signal.SIGTERM, lambda *_: sys.exit(0))
    print("=" * 50, flush=True)
    print("USB Video Player - Starting", flush=True)
    print("=" * 50, flush=True)
    
    # Check for video player
    player_cmd = check_video_player()
    if not player_cmd:
        print("ERROR: No video player found!", flush=True)
        print("Please install one of: mpv, omxplayer, or vlc", flush=True)
        print("For Raspberry Pi, install with:", flush=True)
        print("  sudo apt-get update", flush=True)
        print("  sudo apt-get install mpv", flush=True)
        sys.exit(1)
    
    print(f"Using video player: {player_cmd}", flush=True)
    
    # Wait for USB stick
    usb_path = wait_for_usb()
    if not usb_path:
        print("Failed to detect USB stick. Exiting.", flush=True)
        sys.exit(1)
    
    # Main loop: wait for USB, find videos, play, repeat if USB removed
    while True:
        # Wait for USB stick
        usb_path = wait_for_usb()
        if not usb_path:
            print("Failed to detect USB stick. Retrying...", flush=True)
            time.sleep(CHECK_INTERVAL)
            continue
        
        # Find video files
        video_files = find_video_files(usb_path)
        
        if not video_files:
            print(f"No video files found in {os.path.join(usb_path, VIDEO_FOLDER_NAME)}", flush=True)
            print(f"Supported formats: {', '.join(VIDEO_EXTENSIONS)}", flush=True)
            print("Waiting for videos to be added or USB to be reinserted...", flush=True)
            time.sleep(10)
            continue
        
        # Play videos (returns False if USB was removed)
        playback_complete = play_videos(video_files, player_cmd, usb_path)
        
        if playback_complete:
            # User interrupted or normal exit
            break
        
        # USB was removed, wait and retry
        print("USB removed during playback. Waiting for reinsertion...", flush=True)
        time.sleep(CHECK_INTERVAL)


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        print("\nExiting...", flush=True)
        sys.exit(0)
    except Exception as e:
        print(f"Fatal error: {e}", flush=True)
        import traceback
        traceback.print_exc()
        sys.exit(1)
