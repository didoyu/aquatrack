"""Installer-only label. Read a registered key privately, never via argv."""
from getpass import getpass
import hashlib
import hmac
import re


def label(raw):
    if not re.fullmatch(r"[A-Za-z0-9_-]{43}", raw):
        raise ValueError("Expected the existing 43-character device key.")
    verifier = hashlib.sha256(raw.encode()).digest()
    def derive(tag):
        return hmac.new(verifier, tag, hashlib.sha256).hexdigest()
    return "AquaTrack-" + derive(b"label-v1")[:6], derive(b"setup-v1")[:20]


if __name__ == "__main__":
    import sys
    if not sys.stdin.isatty():
        raise SystemExit("Use a private interactive console.")
    name, password = label(getpass("Device registration key (hidden): "))
    print("Private sensor label. Do not log or share.")
    print(name, password, "http://192.168.4.1/", sep="\n")
