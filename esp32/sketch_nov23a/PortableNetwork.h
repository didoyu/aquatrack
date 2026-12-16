#pragma once
#include <atomic>
#include <ESPmDNS.h>
#include <Preferences.h>
#include <WebServer.h>
#include <esp_random.h>
#include <mbedtls/md.h>
#include <cJSON.h>
#include "NetworkPolicy.h"

namespace aqua {
Preferences prefs;
Profile active{}, trial{};
WebServer portal(80);
String target, setupPassword, nonce, label;
uint8_t verifier[32];
bool configured = false, portalOpen = false, testing = false, online = false, mdns = false;
std::atomic<bool> ready{false};
uint32_t portalUntil, nextPortal, trialUntil, retryWifi, verifyAt;
Backoff backend;
constexpr uint32_t RECOVERY_MS = 120000, PORTAL_MS = 600000;
QueueHandle_t outbound, results;
struct Reading { char json[384]; };

String hex(const uint8_t* bytes, size_t count) {
  String text;
  const char* digits = "0123456789abcdef";
  for (size_t i = 0; i < count; ++i) {
    text += digits[bytes[i] >> 4];
    text += digits[bytes[i] & 15];
  }
  return text;
}

String randomNonce() {
  uint8_t bytes[16];
  esp_fill_random(bytes, sizeof bytes);
  return hex(bytes, sizeof bytes);
}

String mac(const String& message) {
  uint8_t bytes[32];
  if (mbedtls_md_hmac(mbedtls_md_info_from_type(MBEDTLS_MD_SHA256), verifier, sizeof verifier,
                      (const uint8_t*)message.c_str(), message.length(), bytes)) return "";
  return hex(bytes, sizeof bytes);
}

void connectStation(const Profile& p) {
  WiFi.disconnect(false, false);
  WiFi.begin(p.ssid, p.password);
  retryWifi = millis() + 30000;
}

void setupForm() {
  if (!portalOpen || portal.client().localIP() != WiFi.softAPIP() ||
      portal.hostHeader() != "192.168.4.1") {
    portal.send(403);
    return;
  }
  portal.sendHeader("Cache-Control", "no-store");
  portal.sendHeader("X-Frame-Options", "DENY");
  portal.sendHeader("Content-Security-Policy", "default-src 'none'; style-src 'unsafe-inline'; form-action 'self'");
  if (portal.method() == HTTP_GET) {
    String page = F("<meta name=viewport content='width=device-width,initial-scale=1'>"
      "<style>body{font:18px system-ui;color:#075985;max-width:24em;margin:2em auto;padding:1em}"
      "input,button{display:block;font:inherit;margin:.5em 0 1em;width:100%}</style>"
      "<h2>AquaTrack sensor</h2><form method=post autocomplete=off>"
      "2.4 GHz Wi-Fi name<input name=s maxlength=32 required>"
      "Wi-Fi password<input name=p type=password minlength=8 maxlength=63 required>"
      "Optional hub private IPv4<input name=i maxlength=15>"
      "<input type=hidden name=n value='");
    page += nonce + "'><button>Join Wi-Fi</button></form>";
    portal.send(200, "text/html", page);
    return;
  }
  if (testing || !nonce.length() || portal.arg("n") != nonce) {
    portal.send(403, "text/plain", "Refresh the setup page.");
    return;
  }
  String s = portal.arg("s"), p = portal.arg("p"), i = portal.arg("i");
  trial = {};
  trial.version = 1;
  s.toCharArray(trial.ssid, sizeof trial.ssid);
  p.toCharArray(trial.password, sizeof trial.password);
  i.toCharArray(trial.fallback, sizeof trial.fallback);
  if (!valid(trial) || s.length() != strlen(trial.ssid) || p.length() != strlen(trial.password)
      || i.length() != strlen(trial.fallback)) {
    trial = {};
    portal.send(400, "text/plain", "Check Wi-Fi name, password length and optional private IPv4.");
    return;
  }
  portal.send(202, "text/plain", "Joining. Setup closes on success. If still available after 35 seconds, reconnect and retry.");
  nonce = randomNonce();
  testing = true;
  trialUntil = millis() + 30000;
  connectStation(trial);
}

void closePortal() {
  portal.stop();
  WiFi.softAPdisconnect(true);
  portalOpen = false;
  nonce = "";
  nextPortal = millis() + RECOVERY_MS;
}

void openPortal() {
  nextPortal = millis() + 30000;
  if (!WiFi.softAP(label.c_str(), setupPassword.c_str(), 1, false, 1)) return;
  nonce = randomNonce();
  portal.begin();
  portalOpen = true;
  portalUntil = millis() + PORTAL_MS;
  Serial.println("[WiFi] Secured setup available at 192.168.4.1");
}

void options(HTTPClient& http) {
  http.setConnectTimeout(1500);
  http.setTimeout(3000);
  http.setFollowRedirects(HTTPC_DISABLE_FOLLOW_REDIRECTS);
  http.setReuse(false);
}

bool probe(const char* ip) {
  String base = String("http://") + ip + ":8000/api/";
  WiFiClient socket;
  HTTPClient http;
  options(http);
  if (!http.begin(socket, base + "health/") || http.GET() != 200 ||
      http.getSize() < 1 || http.getSize() > 256) return false;
  cJSON* body = cJSON_Parse(http.getString().c_str());
  const char* status = cJSON_GetStringValue(cJSON_GetObjectItemCaseSensitive(body, "status"));
  const char* service = cJSON_GetStringValue(cJSON_GetObjectItemCaseSensitive(body, "service"));
  bool healthy = status && service && !strcmp(status, "ok") && !strcmp(service, "aquatrack");
  cJSON_Delete(body);
  http.end();
  if (!healthy) return false;

  // An HTTP health response alone must never cause transmission of DEVICE_KEY.
  String challenge = randomNonce();
  String expected = mac("hub:" + challenge);
  if (expected.length() != 64 || !http.begin(socket, base + "ingest/proof/")) return false;
  http.addHeader("X-Aqua-Challenge", hex(verifier, 8) + ":" + challenge + ":" + mac("probe:" + challenge));
  if (http.GET() != 200 || http.getSize() != 64 || http.getString() != expected) return false;
  http.end();
  target = base;
  return true;
}

bool post(const char* path, const char* payload) {
  if (!target.length() || WiFi.status() != WL_CONNECTED) return false;
  WiFiClient socket;
  HTTPClient http;
  options(http);
  if (!http.begin(socket, target + path)) return false;
  http.addHeader("Content-Type", "application/json");
  http.addHeader("X-Device-Key", DEVICE_KEY);
  int code = http.POST(String(payload));
  Serial.printf("[AquaTrack] %s HTTP %d\n", path, code);
  http.end();
  return code >= 200 && code < 300;
}

void networkTick() {
  uint32_t now = millis();
  if (portalOpen) portal.handleClient();
  now = millis();
  if (testing) {
    if (WiFi.status() == WL_CONNECTED && WiFi.SSID() == trial.ssid) {
      if (save(prefs, trial, active)) {
        configured = true;
        testing = false;
        trial = {};
        closePortal();
      } else {
        Serial.println("[WiFi] Cannot persist settings.");
        trialUntil = now;
      }
    }
    if (testing && !due(now, trialUntil)) return;
    if (testing) {
      testing = false;
      trial = {};
      WiFi.disconnect(false, false);
      if (configured) connectStation(active);
      return;
    }
  }
  if (!configured || WiFi.status() != WL_CONNECTED) {
    if (online) {
      Serial.println("[WiFi] Disconnected!");
      digitalWrite(WIFI_LED_PIN, LOW);
      online = false;
      target = "";
      ready = false;
      nextPortal = now + RECOVERY_MS;
      if (mdns) MDNS.end();
      mdns = false;
    }
    if (portalOpen && due(now, portalUntil)) closePortal();
    if (!portalOpen && due(now, nextPortal)) openPortal();
    if (configured && due(now, retryWifi)) connectStation(active);
    return;
  }
  if (!online) {
    if (portalOpen) closePortal();
    digitalWrite(WIFI_LED_PIN, HIGH);
    online = true;
    backend.reset(now);
  }
  if (!due(now, backend.deadline)) return;
  if (!target.length() || due(now, verifyAt)) {
    ready = false;
    bool reconnect = !target.length();
    target = "";
    if (!mdns) mdns = MDNS.begin(label.c_str());
    String host = mdns ? MDNS.queryHost("aquatrack", 1500).toString() : "";
    if (!discover(host.c_str(), active.fallback, probe) ||
        (reconnect && !post("ingest/heartbeat/", (String("{\"firmware_version\":\"") + FIRMWARE_VER + "\"}").c_str()))) {
      target = "";
      backend.fail(millis());
      return;
    }
    verifyAt = millis() + 60000;
  }
  ready = true;
  Reading item;
  if (xQueueReceive(outbound, &item, 0) == pdTRUE) {
    ready = false;
    bool sent = post("ingest/readings/", item.json);
    if (sent) backend.reset(millis());
    else {
      target = "";
      backend.fail(millis());
    }
    xQueueSend(results, &sent, 0);
  }
}

void worker(void*) {
  WiFi.persistent(false);
  WiFi.mode(WIFI_STA);
  WiFi.setSleep(false);
  WiFi.setAutoReconnect(false);
  if (!prefs.begin("aqua-net", false) || strlen(DEVICE_KEY) != 43 ||
      mbedtls_md(mbedtls_md_info_from_type(MBEDTLS_MD_SHA256),
                 (const uint8_t*)DEVICE_KEY, strlen(DEVICE_KEY), verifier)) {
    Serial.println("[WiFi] Check NVS and registration.");
    vTaskDelete(nullptr);
    return;
  }
  setupPassword = mac("setup-v1").substring(0, 20);
  label = "AquaTrack-" + mac("label-v1").substring(0, 6);
  if (setupPassword.length() != 20) {
    vTaskDelete(nullptr);
    return;
  }
  configured = load(prefs, active);
  nextPortal = millis() + (configured ? RECOVERY_MS : 0);
  portal.on("/", HTTP_GET, setupForm);
  portal.on("/", HTTP_POST, setupForm);
  if (configured) connectStation(active);
  for (;;) {
    networkTick();
    delay(20);
  }
}

void begin() {
  outbound = xQueueCreate(1, sizeof(Reading));
  results = xQueueCreate(1, sizeof(bool));
  if (!outbound || !results || xTaskCreate(worker, "aqua-net", 12288, nullptr, 1, nullptr) != pdPASS) {
    Serial.println("[WiFi] Network task allocation failed.");
    outbound = nullptr;
  }
}
}  // namespace aqua
