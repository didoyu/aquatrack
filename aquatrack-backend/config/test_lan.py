from concurrent.futures import ThreadPoolExecutor
from socket import AF_INET
from threading import Event
from types import SimpleNamespace
from unittest.mock import patch

from django.test import SimpleTestCase, override_settings

from .lan import local_hosts


@override_settings(ALLOWED_HOSTS=local_hosts(["*", ".local", "192.168.1.99", "hub.local"]))
class NetworkTests(SimpleTestCase):
    def test_pi_health_bypasses_busy_application(self):
        from config.wsgi import pi_application

        entered, release = Event(), Event()

        def serve(environ, start_response):
            if environ["PATH_INFO"] != "/api/health/":
                entered.set()
                release.wait(5)
            return environ["PATH_INFO"]

        def call(path):
            return pi_application({"PATH_INFO": path, "REQUEST_METHOD": "GET"}, None)

        with patch("config.wsgi.application", serve), ThreadPoolExecutor(2) as pool:
            work = pool.submit(call, "/api/households/")
            try:
                self.assertTrue(entered.wait(2))
                self.assertEqual(pool.submit(call, "/api/health/").result(2), "/api/health/")
                self.assertFalse(work.done())
            finally:
                release.set()

    @patch("config.lan.psutil.net_if_addrs")
    def test_health_across_dhcp_change(self, interfaces):
        def health(host):
            return self.client.get("/api/health/", HTTP_HOST=host + ":8000")

        for address in ("192.168.1.10", "10.2.3.4"):
            interfaces.return_value = {"wlan0": [SimpleNamespace(family=AF_INET, address=address)]}
            for host in ("aquatrack.local", "hub.local", "localhost", address):
                self.assertEqual(health(host).json(), {"status": "ok", "service": "aquatrack"})
            for host in ("other.local", "example.org", "192.168.1.99"):
                self.assertEqual(health(host).status_code, 400)
        self.assertEqual(health("192.168.1.10").status_code, 400)
