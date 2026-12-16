"""Local supervisor. The only UI input accepted is a bounded Wi-Fi enrollment record."""
import contextlib
import hmac
import json
from pathlib import Path
import re
import select
import signal
import socket
import subprocess
import sys
import time

from aqua_wifi import valid
from hub_label import read, redeem
from hub_network import ADDRESS, Radio

NFT = "/usr/sbin/nft"
TABLE = "aquatrack_setup"
WINDOW = 300
GRACE = 120
COOLDOWN = 120


def candidate(packet, owner):
    if not packet or len(packet) > 2048:
        return None
    try:
        fields = json.loads(packet.decode("utf-8"))
        if (type(fields) is dict and set(fields) == {"ssid", "password", "code"}
                and all(type(v) is str for v in fields.values())
                and hmac.compare_digest(fields["code"].encode(), owner.encode())
                and valid(fields["ssid"], fields["password"])):
            return fields["ssid"], fields["password"]
    except (ValueError, RecursionError):
        pass
    return None


def rules(device):
    # device has already been allowlisted by Radio. Restrict only the setup radio.
    if not re.fullmatch("[a-zA-Z0-9_-]{1,15}", device):
        raise ValueError("Invalid interface")
    return f"""table inet {TABLE} {{
 chain input {{
  type filter hook input priority -50; policy accept;
  iifname "{device}" udp sport 68 udp dport 67 accept
  iifname "{device}" ip saddr 192.168.77.10-192.168.77.40 ip daddr {ADDRESS} tcp dport 80 accept
  iifname "{device}" drop
  ip daddr {ADDRESS} tcp dport 80 drop
 }}
 chain forward {{
  type filter hook forward priority -50; policy accept;
  iifname "{device}" drop
  oifname "{device}" drop
 }}
}}
"""


def remove_guard():
    subprocess.run([NFT, "delete", "table", "inet", TABLE], check=True, timeout=8)


@contextlib.contextmanager
def guard(radio):
    subprocess.run([NFT, "-f", "-"], input=rules(radio.name), text=True, check=True, timeout=8)
    try:
        yield
    finally:
        if radio.ap is None:
            try:
                remove_guard()
            except Exception:
                # Restart via systemd cleanup rather than leave a filtering table on station Wi-Fi.
                raise SystemExit(1) from None


@contextlib.contextmanager
def process(args, **kwargs):
    child = subprocess.Popen(args, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                             stderr=subprocess.DEVNULL, **kwargs)
    try:
        yield child
    finally:
        if child.poll() is None:
            child.terminate()
            try:
                child.wait(3)
            except subprocess.TimeoutExpired:
                child.kill()
                child.wait()


def serve(radio, owner, manual):
    import pwd
    account = pwd.getpwnam("aquatrack-form")
    dns = ["/usr/sbin/dnsmasq", "--keep-in-foreground", "--conf-file=/dev/null",
           "--user=nobody", "--group=nogroup", "--port=0", "--bind-interfaces",
           "--interface=" + radio.name, "--except-interface=lo", "--pid-file=",
           "--leasefile-ro", "--dhcp-range=192.168.77.10,192.168.77.40,255.255.255.0,5m",
           "--dhcp-option=3", "--dhcp-option=6", "--no-hosts", "--no-resolv", "--quiet-dhcp"]
    parent, child = socket.socketpair(socket.AF_UNIX, socket.SOCK_SEQPACKET)
    with parent, child, socket.socket() as listener, contextlib.ExitStack() as stack:
        listener.setsockopt(socket.SOL_SOCKET, socket.SO_BINDTODEVICE, radio.name.encode() + b"\0")
        listener.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        listener.bind((ADDRESS, 80))
        listener.listen(4)
        dhcp = stack.enter_context(process(dns))
        fds = (listener.fileno(), child.fileno())
        web = stack.enter_context(process(
            ["/usr/bin/python3", "-I", "-B", str(Path(__file__).with_name("hub_page.py")), *map(str, fds)],
            user=account.pw_uid, group=account.pw_gid, extra_groups=(), pass_fds=fds,
            env={"LANG": "C.UTF-8"}, cwd="/"))
        child.close()
        listener.close()
        end = time.monotonic() + WINDOW
        attempts = 0
        while time.monotonic() < end and attempts < 8:
            if not radio.live() or (not manual and radio.wired()):
                return None
            if dhcp.poll() is not None or web.poll() is not None:
                raise RuntimeError("Portal unavailable")
            if select.select([parent], [], [], 2)[0]:
                packet = parent.recv(2049)
                if not packet:
                    return None
                attempts += 1
                result = candidate(packet, owner)
                parent.sendall(b"Y" if result else b"N")
                if result:
                    with contextlib.suppress(subprocess.TimeoutExpired):
                        web.wait(2)
                    time.sleep(1)
                    return result
                time.sleep(1)
    return None


def provision(radio, label, manual, portal=serve, firewall=guard):
    if not manual and (radio.wired() or radio.station()):
        return False
    radio.prepare()
    succeeded = False
    try:
        with firewall(radio):
            try:
                radio.open(label)
                request = portal(radio, label["owner"], manual)
            finally:
                # Wait for AP deactivation before attempting station mode.
                radio.close()
        if request and (manual or not radio.wired()):
            radio.connect(*request)
            succeeded = True
        return succeeded
    finally:
        if not succeeded and radio.ap is None:
            radio.resume()


class Schedule:
    def __init__(self):
        self.lost = None
        self.next_scan = self.next_window = 0

    def due(self, now, radio, label):
        usable = radio.wired() or radio.station()
        if usable:
            self.lost = None
        elif self.lost is None:
            self.lost = now
        if now < self.next_window:
            return None
        if not usable:
            return False if now - self.lost >= GRACE else None
        if now >= self.next_scan:
            self.next_scan = now + 60
            if redeem(label, radio.visible()):
                return True
        return None


def cleanup():
    # A crashed supervisor's volatile AP is tied to its D-Bus connection.
    # Do not lift the guard while the radio is still hosting it.
    probe = subprocess.run([NFT, "list", "table", "inet", TABLE], capture_output=True, timeout=8)
    if probe.returncode == 0:
        import dbus
        radio = Radio(dbus)
        for _ in range(15):
            if radio.prop(radio.radio, "Device.Wireless", "Mode") != 3:
                remove_guard()
                return
            time.sleep(1)
        raise RuntimeError("Setup guard retained")


def main():
    import dbus
    label = read()
    timer = Schedule()
    radio = Radio(dbus)
    while True:
        manual = timer.due(time.monotonic(), radio, label)
        if manual is not None:
            try:
                success = provision(radio, label, manual)
                print("Wi-Fi profile saved." if success else "Setup window closed.", flush=True)
            except Exception:
                print("Setup failed. Saved profiles retained.", flush=True)
                if radio.ap is not None:
                    return 1
            timer.next_window = time.monotonic() + COOLDOWN
        time.sleep(5)


def stop(*_):
    raise SystemExit(0)


if __name__ == "__main__":
    signal.signal(signal.SIGTERM, stop)
    try:
        if sys.argv[1:] == ["cleanup"]:
            cleanup()
        else:
            sys.exit(main())
    except Exception:
        sys.exit("Hub supervisor unavailable. Check local prerequisites.")

