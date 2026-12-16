"""Manual QA helper for a fresh, dedicated AquaRelease AVD. Synthetic LAN fixtures only."""
import json
import re
import secrets
import subprocess
import threading
import time
import xml.etree.ElementTree as ET
from datetime import date
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlsplit

APP = "com.didoyu.aquatrack"
SERIAL = "emulator-5584"
PORT = 18432
HOST = f"10.0.2.2:{PORT}"
HOME = {"id": 1, "name": "QA Household"}
DATE = date.today().replace(day=1).isoformat() + "T09:00:00Z"
TOKEN = secrets.token_hex(16)
PASSWORD = secrets.token_hex(6)
offline = threading.Event()
drop_connection = threading.Event()
seen = []


class Fixtures(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, *args):
        pass

    def reply(self, status, data):
        body = json.dumps(data).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)
        print(status, urlsplit(self.path).path, flush=True)

    def do_POST(self):
        if self.headers.get("Host") != HOST:
            return self.reply(400, {})
        data = json.loads(self.rfile.read(int(self.headers.get("Content-Length", 0))))
        if (self.path != "/api/auth/login/" or data.get("email") != "qa@example.test"
                or data.get("password") != PASSWORD):
            return self.reply(401, {})
        seen.append("login")
        self.reply(200, dict(user=dict(id=1, email="qa@example.test", first_name="QA",
                                      last_name="Tester", role="homeowner", is_superuser=False),
                             access=TOKEN, refresh=secrets.token_hex(16)))

    def do_GET(self):
        path = urlsplit(self.path).path
        if self.headers.get("Host") != HOST:
            return self.reply(400, {})
        if drop_connection.is_set():
            self.close_connection = True
            return
        if offline.is_set():
            return self.reply(503, {})
        if path == "/api/health/":
            if self.headers.get("Authorization"):
                return self.reply(403, {})
            seen.append("health")
            return self.reply(200, dict(status="ok", service="aquatrack"))
        if self.headers.get("Authorization") != "Bearer " + TOKEN:
            return self.reply(401, {})
        responses = {
            "/api/households/": dict(results=[HOME]),
            "/api/households/1/dashboard/": dict(household=HOME, last_reading_at=DATE,
                current_flow_rate=1.5, current_pressure=32, current_water_volume_liters=300,
                today_consumption_liters=50, devices=[], active_leak=None, unread_alerts=0,
                current_bill=123, projected_bill=250),
            "/api/households/1/monthly-metrics/": [dict(month=DATE[:10], reading_count=1,
                average_flow_rate_lpm=1.5, average_pressure_psi=32, total_consumption_liters=300,
                estimated_bill_php=123)],
            "/api/households/1/usage/": [dict(id=1, period_type="daily", period_start=DATE,
                total_consumption=50, total_cubic_meters=0.05)],
            "/api/readings/": dict(results=[]),
            "/api/billing/forecast/": dict(schedule="QA tariff", current_bill=123, predicted_bill=250,
                consumed_to_date=0.3, predicted_consumption=1, method="run_rate", average_flow_rate=1.5,
                cost_per_cubic_meter=1, current_bill_breakdown=[], breakdown=[], monthly_usage=[]),
        }
        if path not in responses:
            return self.reply(404, {})
        seen.append(path)
        self.reply(200, responses[path])


def adb(*args):
    return subprocess.check_output(["adb", "-s", SERIAL, *map(str, args)], timeout=30).decode(
        "utf-8", errors="replace")


def start():
    adb("shell", "am", "start", "-W", "-n", APP + "/.MainActivity")


def screen():
    adb("shell", "uiautomator", "dump", "/data/local/tmp/aqua-check.xml")
    root = ET.fromstring(adb("exec-out", "cat", "/data/local/tmp/aqua-check.xml"))
    return [node.attrib for node in root.iter("node") if node.get("package") == APP]


def wait_for(text, seconds=45, exact=False):
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        try:
            nodes = screen()
        except (ET.ParseError, subprocess.CalledProcessError):
            time.sleep(1)
            continue
        for node in nodes:
            values = [node.get(k, "").strip().lower() for k in ("text", "content-desc")]
            if any((text.lower() == v if exact else text.lower() in v) for v in values):
                print("PASS", text, flush=True)
                return node
        time.sleep(1)
    raise RuntimeError("Screen missing: " + text + "; fixture endpoints " + str(sorted(set(seen))))


def tap(node):
    x, y, right, bottom = map(int, re.findall(r"\d+", node["bounds"]))
    adb("shell", "input", "tap", (x+right)//2, (y+bottom)//2)


def fill(index, value):
    tap([n for n in screen() if n["class"] == "android.widget.EditText"][index])
    time.sleep(1)
    adb("shell", "input", "keycombination", "113", "29")
    adb("shell", "input", "keyevent", "67")
    adb("shell", "input", "text", value)
    time.sleep(1)
    if "mInputShown=true" in adb("shell", "dumpsys", "input_method"):
        adb("shell", "input", "keyevent", "BACK")
        time.sleep(0.5)
    field = [n for n in screen() if n["class"] == "android.widget.EditText"][index]
    if field.get("password") != "true" and field["text"] != value:
        raise RuntimeError("Emulator text entry mismatch")


def run():
    if adb("emu", "avd", "name").splitlines()[0].strip() != "AquaRelease":
        raise RuntimeError("Requires dedicated AquaRelease test AVD")
    start()
    wait_for("Disconnected")
    fill(0, HOST)
    tap(next(
        n for n in screen() if "Connect" in [n.get("text"), n.get("content-desc")]))
    wait_for("Welcome back")
    fill(0, "qa@example.test")
    fill(1, PASSWORD)
    tap(wait_for("Sign in", 15, exact=True))
    wait_for("QA Household")
    tap(wait_for("Usage", exact=True))
    wait_for("Compare monthly metrics")
    wait_for("300 L")
    tap(wait_for(", Bill"))
    wait_for("QA tariff")
    wait_for("123.00")
    adb("shell", "am", "force-stop", APP)
    time.sleep(2)
    start()
    wait_for("QA Household")
    for fault in (offline, drop_connection):
        fault.set()
        wait_for("Disconnected", 75)
        count = seen.count("/api/households/1/dashboard/")
        fault.clear()
        wait_for("QA Household", 50)
        for _ in range(35):
            if seen.count("/api/households/1/dashboard/") > count:
                break
            time.sleep(1)
        else:
            raise RuntimeError("No authenticated dashboard request after recovery")
        print("PASS recovery after", "HTTP 503" if fault is offline else "dropped TCP connections")
    assert seen.count("login") == 1
    assert {"/api/households/1/dashboard/", "/api/households/1/monthly-metrics/",
            "/api/billing/forecast/"}.issubset(seen), sorted(set(seen))
    print("PASS restart and outage recovery with one synthetic login")


if __name__ == "__main__":
    with ThreadingHTTPServer(("127.0.0.1", PORT), Fixtures) as server:
        threading.Thread(target=server.serve_forever, daemon=True).start()
        try:
            run()
        finally:
            server.shutdown()

