"""Private provisioning material. Generate once on the hub from a local installer TTY."""
import json
import os
from pathlib import Path
import re
import secrets
import sys

CONFIG = Path("/etc/aquatrack-hub/label.json")
STATE = Path("/var/lib/aquatrack-hub")


def generate():
    return {"ssid": "AquaTrack-Hub-" + secrets.token_hex(4),
            "password": secrets.token_hex(16), "owner": secrets.token_hex(10),
            "wake": ["AT-" + secrets.token_hex(12) for _ in range(8)]}


def checked(data):
    if (not isinstance(data, dict) or set(data) != {"ssid", "password", "owner", "wake"}
            or not re.fullmatch("AquaTrack-Hub-[0-9a-f]{8}", data["ssid"])
            or not re.fullmatch("[0-9a-f]{32}", data["password"])
            or not re.fullmatch("[0-9a-f]{20}", data["owner"])
            or len(data["wake"]) != 8 or len(set(data["wake"])) != 8
            or not all(re.fullmatch("AT-[0-9a-f]{24}", x) for x in data["wake"])):
        raise ValueError("Invalid hub label")
    return data


def read():
    if CONFIG.stat().st_uid or CONFIG.stat().st_mode & 0o077:
        raise PermissionError("Private label must be root-only")
    return checked(json.loads(CONFIG.read_text()))


def redeem(label, visible, state=STATE):
    # The broadcast name is observable. Burn it durably before changing radio mode.
    for name in label["wake"]:
        if name.encode() not in visible:
            continue
        import hashlib
        marker = state / hashlib.sha256(name.encode()).hexdigest()
        try:
            with marker.open("xb") as file:
                os.fsync(file.fileno())
        except FileExistsError:
            continue
        if os.name != "posix":  # Host tests. Directory fsync is supported on the Pi.
            return True
        directory = os.open(state, os.O_RDONLY)
        try:
            os.fsync(directory)
        finally:
            os.close(directory)
        return True
    return False


if __name__ == "__main__":
    if os.geteuid() or not sys.stdout.isatty() or not sys.stdin.isatty():
        raise SystemExit("Run only as installer on a private terminal.")
    os.umask(0o077)
    if not CONFIG.exists():
        with CONFIG.open("x") as file:
            json.dump(generate(), file)
            file.flush()
            os.fsync(file.fileno())
    data = read()
    print("Private AquaTrack Hub label — keep with owner")
    print("Wi-Fi:", data["ssid"], "\nPassword:", data["password"])
    print("http://192.168.77.1/\nOwner code:", data["owner"])
    print("One-use phone hotspot names (cross off after use):")
    print(*data["wake"], sep="\n")

