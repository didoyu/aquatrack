"""Unprivileged, one-window form. Inherits a pre-bound listener and a private IPC channel."""
from http.server import BaseHTTPRequestHandler, HTTPServer
from ipaddress import IPv4Address
import json
import os
import re
import secrets
import socket
import sys
from urllib.parse import parse_qsl

HOST = "192.168.77.1"
ORIGIN = "http://" + HOST
LIMIT = 1024
PAGE = """<!doctype html><html lang=en><meta charset=utf-8>
<meta name=viewport content="width=device-width,initial-scale=1">
<title>AquaTrack Hub</title>
<style>
body{background:#eef7fa;color:#103951;font:17px system-ui;margin:0}
main{margin:5vh auto;max-width:26rem;padding:1.4rem;background:white;border-radius:1.25rem}
b{color:#056787}h1{font-size:1.55rem}p{line-height:1.5}
input,button{display:block;width:100%;box-sizing:border-box;padding:.85rem;
font:inherit;border:1px solid #7399aa;border-radius:.65rem;margin:.4rem 0 1.1rem}
button{background:#006d85;color:white;border:0;font-weight:700}
</style><main><b>AquaTrack Hub</b>"""


def form(token):
    return PAGE + """<h1>Connect your hub</h1>
<p>Use your home Wi-Fi details. The owner code is on your hub label.</p>
<form method=post action=/join autocomplete=off>
<label>Owner code<input name=code type=password autocapitalize=none required minlength=20 maxlength=20></label>
<label>Home Wi-Fi name<input name=ssid autocapitalize=none spellcheck=false maxlength=32 required></label>
<label>Home Wi-Fi password<input name=password type=password minlength=8 maxlength=63 required></label>
<input type=hidden name=token value="%s">
<p>Setup Wi-Fi will close while the hub tries your network. Rejoin your home Wi-Fi and allow up to a minute.</p>
<button>Connect hub</button></form></main>""" % token


def allowed(host, source):
    return (host == HOST and int(IPv4Address("192.168.77.10")) <= int(IPv4Address(source))
            <= int(IPv4Address("192.168.77.40")))


def parse(raw, token):
    text = raw.decode("ascii")
    if len(raw) > LIMIT or re.search(r"%(?![0-9A-Fa-f]{2})", text):
        raise ValueError()
    pairs = parse_qsl(text, strict_parsing=True, errors="strict", max_num_fields=4)
    data = dict(pairs)
    if set(data) != {"code", "ssid", "password", "token"} or not secrets.compare_digest(
            data.pop("token").encode(), token.encode()):
        raise ValueError()
    return json.dumps(data).encode()


class Handler(BaseHTTPRequestHandler):
    server_version = "AquaTrack"
    sys_version = ""
    timeout = 3

    def log_message(self, *args):
        pass

    def reply(self, status, content):
        raw = content.encode()
        self.send_response(status)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Security-Policy", "default-src 'none'; style-src 'unsafe-inline'; "
                         "base-uri 'none'; frame-ancestors 'none'; form-action 'self'")
        self.send_header("X-Frame-Options", "DENY")
        self.send_header("Referrer-Policy", "same-origin")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Content-Length", str(len(raw)))
        self.send_header("Connection", "close")
        self.end_headers()
        self.wfile.write(raw)

    def local(self):
        return (self.headers.get_all("Host") == [HOST] and
                allowed(self.headers["Host"], self.client_address[0]))

    def do_GET(self):
        if self.path != "/" or not self.local():
            return self.reply(403, "Unavailable")
        self.reply(200, form(self.server.token))

    def do_POST(self):
        if (self.path != "/join" or not self.local() or
                self.headers.get_all("Origin") != [ORIGIN] or
                self.headers.get_all("Content-Type") != ["application/x-www-form-urlencoded"] or
                "Transfer-Encoding" in self.headers or len(self.headers.get_all("Content-Length", [])) != 1):
            return self.reply(403, "Unavailable")
        try:
            length = int(self.headers["Content-Length"])
            if not 0 < length <= LIMIT:
                raise ValueError()
            raw = self.rfile.read(length)
            if len(raw) != length:
                raise ValueError()
            message = parse(raw, self.server.token)
        except ValueError:
            return self.reply(400, "Refresh the page and check all fields.")
        self.server.channel.sendall(message)
        if self.server.channel.recv(1) != b"Y":
            return self.reply(403, "Check owner code and Wi-Fi details. Go back to retry.")
        self.server.done = True
        self.reply(202, PAGE + "<h1>Trying home Wi-Fi</h1><p>Reconnect your phone to your home network. "
                   "If setup returns, check the password and try again.</p></main>")


class Page(HTTPServer):
    def handle_error(self, *args):
        pass


if __name__ == "__main__":
    if os.geteuid() == 0:
        raise SystemExit("Refusing privileged web service")
    with Page((HOST, 80), Handler, bind_and_activate=False) as page:
        page.socket.close()
        page.socket = socket.socket(fileno=int(sys.argv[1]))
        page.channel = socket.socket(fileno=int(sys.argv[2]))
        page.channel.settimeout(4)
        page.token = secrets.token_hex(32)
        page.done = False
        while not page.done:
            page.handle_request()

