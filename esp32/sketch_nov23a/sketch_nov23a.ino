#include <WiFi.h>
#include <HTTPClient.h>
#include "aquatrack_config.h"

// --- Wi-Fi & AquaTrack Backend Config ---
const char* FIRMWARE_VER  = "1.1.0";

#define FLOW_SENSOR_PIN 27
#define PRESSURE_SENSOR_PIN 34
#define WIFI_LED_PIN    2   // Onboard blue LED on most ESP32 Dev Boards

const unsigned long SAMPLE_MS = 1000;
const unsigned long SEND_MS   = 5000;

const int PRESSURE_SAMPLES = 20;
const float PRESSURE_DIVIDER_RATIO = 1.5f;
const float PRESSURE_MIN_SENSOR_V = 0.5f;
const float PRESSURE_MAX_SENSOR_V = 4.5f;
const float PRESSURE_MAX_MPA = 1.6f;
const float PRESSURE_FAULT_MIN_SENSOR_V = 0.1f;
const float PRESSURE_FAULT_MAX_SENSOR_V = 4.9f;
const float PSI_PER_MPA = 145.0377f;

volatile uint32_t pulseCount = 0;
portMUX_TYPE pulseMux = portMUX_INITIALIZER_UNLOCKED;

unsigned long oldTime = 0;
unsigned long lastSuccessfulSendTime = 0;
unsigned long lastAttemptTime = 0;
unsigned long lastWifiAttempt = 0;

// Calibration factor for YF-S201 (typically 4.5 to 7.5 depending on exact model)
// Formula: Pulse frequency (Hz) = 7.5 * Flow rate (L/min)
const float calibrationFactor = 7.5;

float flowRate = 0.0f;
float totalLitres = 0.0f;
float windowLitres = 0.0f;
uint32_t windowPulseCount = 0;
bool heartbeatSent = false;
bool wasWifiConnected = false; // Tracks state change for debug logging

// Interrupt Service Routine (ISR) - must be in IRAM on ESP32
void IRAM_ATTR pulseCounter() {
  portENTER_CRITICAL_ISR(&pulseMux);
  pulseCount++;
  portEXIT_CRITICAL_ISR(&pulseMux);
}

void sendHeartbeat() {
  if (WiFi.status() != WL_CONNECTED) return;
  WiFiClient client;
  HTTPClient http;
  http.setTimeout(3000);
  http.begin(client, String(SERVER_URL) + "/api/ingest/heartbeat/");
  http.addHeader("Content-Type", "application/json");
  http.addHeader("X-Device-Key", DEVICE_KEY);
  String body = String("{\"firmware_version\":\"") + FIRMWARE_VER + "\"}";
  int code = http.POST(body);
  String err = (code > 0) ? http.getString() : http.errorToString(code);
  Serial.printf("[AquaTrack] Heartbeat -> HTTP %d (%s)\n", code, err.c_str());
  if (code >= 200 && code < 300) heartbeatSent = true;
  http.end();
}

bool readPressure(float& pressurePsi, float& pinVoltage, float& sensorVoltage,
                  float& pressureMPa) {
  uint32_t millivoltSum = 0;
  for (int i = 0; i < PRESSURE_SAMPLES; i++) {
    millivoltSum += analogReadMilliVolts(PRESSURE_SENSOR_PIN);
    delay(5);
  }

  pinVoltage = (millivoltSum / static_cast<float>(PRESSURE_SAMPLES)) / 1000.0f;
  sensorVoltage = pinVoltage * PRESSURE_DIVIDER_RATIO;
  if (sensorVoltage < PRESSURE_FAULT_MIN_SENSOR_V ||
      sensorVoltage > PRESSURE_FAULT_MAX_SENSOR_V) {
    return false;
  }

  float pressureFraction =
      (sensorVoltage - PRESSURE_MIN_SENSOR_V) /
      (PRESSURE_MAX_SENSOR_V - PRESSURE_MIN_SENSOR_V);
  if (pressureFraction < 0.0f) pressureFraction = 0.0f;
  if (pressureFraction > 1.0f) pressureFraction = 1.0f;
  pressureMPa = pressureFraction * PRESSURE_MAX_MPA;
  pressurePsi = pressureMPa * PSI_PER_MPA;
  return true;
}

bool postReading(float avgFlowRate, float cumulativeLitres, float pressurePsi,
                 bool pressureValid, float pressurePinVoltage, float pressureSensorVoltage,
                 uint32_t flowPulses, int wifiRssi, uint32_t uptimeSeconds, int intervalSec) {
  if (WiFi.status() != WL_CONNECTED) return false;
  WiFiClient client;
  HTTPClient http;
  http.setTimeout(3000);
  http.begin(client, String(SERVER_URL) + "/api/ingest/readings/");
  http.addHeader("Content-Type", "application/json");
  http.addHeader("X-Device-Key", DEVICE_KEY);

  char payload[384];
  if (pressureValid) {
    snprintf(payload, sizeof(payload),
             "{\"flow_rate\":%.3f,\"water_volume\":%.3f,\"pressure_level\":%.2f,"
             "\"pressure_pin_voltage_v\":%.3f,\"pressure_sensor_voltage_v\":%.3f,"
             "\"flow_pulse_count\":%u,\"wifi_rssi_dbm\":%d,\"uptime_seconds\":%u,"
             "\"sampling_interval\":%d,\"edge_flag\":false}",
             avgFlowRate, cumulativeLitres, pressurePsi, pressurePinVoltage,
             pressureSensorVoltage, static_cast<unsigned int>(flowPulses), wifiRssi,
             static_cast<unsigned int>(uptimeSeconds), intervalSec);
  } else {
    snprintf(payload, sizeof(payload),
             "{\"flow_rate\":%.3f,\"water_volume\":%.3f,\"pressure_level\":null,"
             "\"pressure_pin_voltage_v\":%.3f,\"pressure_sensor_voltage_v\":%.3f,"
             "\"flow_pulse_count\":%u,\"wifi_rssi_dbm\":%d,\"uptime_seconds\":%u,"
             "\"sampling_interval\":%d,\"edge_flag\":false}",
             avgFlowRate, cumulativeLitres, pressurePinVoltage, pressureSensorVoltage,
             static_cast<unsigned int>(flowPulses), wifiRssi,
             static_cast<unsigned int>(uptimeSeconds), intervalSec);
  }

  int code = http.POST(payload);
  String resp = (code > 0) ? http.getString() : http.errorToString(code);
  Serial.printf("[AquaTrack] POST %s -> HTTP %d (%s)\n", payload, code, resp.c_str());
  http.end();
  return code >= 200 && code < 300;
}

void ensureWifi(unsigned long now) {
  if (WiFi.status() == WL_CONNECTED) {
    if (!wasWifiConnected) {
      wasWifiConnected = true;
      lastWifiAttempt = now;
      digitalWrite(WIFI_LED_PIN, HIGH); // Turn ON onboard blue LED
      Serial.printf("[WiFi] Connected! IP: %s | Gateway: %s | RSSI: %d dBm\n",
                    WiFi.localIP().toString().c_str(),
                    WiFi.gatewayIP().toString().c_str(),
                    WiFi.RSSI());
    }
    if (!heartbeatSent) sendHeartbeat();
    return;
  }

  // Handle disconnection state
  if (wasWifiConnected) {
    wasWifiConnected = false;
    lastWifiAttempt = now;
    digitalWrite(WIFI_LED_PIN, LOW); // Turn OFF onboard blue LED
    Serial.println("[WiFi] Disconnected! Auto-reconnecting...");
  }

  heartbeatSent = false;
  // ponytail: rely on ESP-IDF auto-reconnect; only nudge WiFi.reconnect() every 20s
  // (calling WiFi.begin() while STA is already connecting causes `E wifi:sta is connecting, cannot set config`)
  if (now - lastWifiAttempt >= 20000) {
    lastWifiAttempt = now;
    Serial.printf("[WiFi] Still waiting for %s (status=%d)...\n", WIFI_SSID, (int)WiFi.status());
    WiFi.reconnect();
  }
}

void setup() {
  Serial.begin(115200);

  pinMode(WIFI_LED_PIN, OUTPUT);
  digitalWrite(WIFI_LED_PIN, LOW);

  // Use INPUT if using an external voltage divider; INPUT_PULLUP for open-collector sensors
  pinMode(FLOW_SENSOR_PIN, INPUT_PULLUP);
  attachInterrupt(digitalPinToInterrupt(FLOW_SENSOR_PIN), pulseCounter, FALLING);

  pinMode(PRESSURE_SENSOR_PIN, INPUT);
  analogReadResolution(12);
  analogSetPinAttenuation(PRESSURE_SENSOR_PIN, ADC_11db);

  WiFi.mode(WIFI_STA);
  WiFi.setSleep(false);         // Keep radio awake so phone hotspots don't drop the ESP32
  WiFi.setAutoReconnect(true);  // Let ESP-IDF handle background reconnects
  Serial.printf("\n[AquaTrack] Connecting WiFi '%s' -> %s\n", WIFI_SSID, SERVER_URL);
  WiFi.begin(WIFI_SSID, WIFI_PASSWORD);

  oldTime = millis();
  lastSuccessfulSendTime = oldTime;
  lastAttemptTime = oldTime;
  lastWifiAttempt = oldTime;
}

void loop() {
  ensureWifi(millis());
  unsigned long currentTime = millis();

  // Calculate flow every 1000 milliseconds (1 second)
  if ((currentTime - oldTime) >= SAMPLE_MS) {
    portENTER_CRITICAL(&pulseMux);
    uint32_t pulses = pulseCount;
    pulseCount = 0;
    portEXIT_CRITICAL(&pulseMux);

    unsigned long dtMs = currentTime - oldTime;
    oldTime = currentTime;

    // Calculate flow rate in Liters per minute (L/min)
    flowRate = ((1000.0f / dtMs) * pulses) / calibrationFactor;

    // Volume passed in this sample interval (Liters)
    float litresThisSample = flowRate * (dtMs / 60000.0f);
    totalLitres += litresThisSample;
    windowLitres += litresThisSample;
    windowPulseCount += pulses;

    Serial.print("Flow rate: ");
    Serial.print(flowRate, 2);
    Serial.print(" L/min  |  Total: ");
    Serial.print(totalLitres, 3);
    Serial.println(" L");
  }

  // Push aggregated flow sample to AquaTrack backend every 5 seconds
  if ((currentTime - lastAttemptTime) >= SEND_MS) {
    unsigned long elapsedMs = currentTime - lastSuccessfulSendTime;
    unsigned long elapsedSec = max(1UL, (elapsedMs + 500UL) / 1000UL);
    // The backend caps sampling_interval at 3600s; flow_rate still uses the full elapsed time.
    int intervalSec = (int)min(3600UL, elapsedSec);
    float avgFlowRate = (windowLitres * 60.0f) / elapsedSec;
    float pressurePsi = 0.0f;
    float pressurePinVoltage = 0.0f;
    float pressureSensorVoltage = 0.0f;
    float pressureMPa = 0.0f;
    bool pressureValid = readPressure(
        pressurePsi, pressurePinVoltage, pressureSensorVoltage, pressureMPa);
    if (pressureValid) {
      Serial.printf("[Pressure] Pin: %.3f V | Sensor: %.3f V | %.3f MPa | %.2f PSI\n",
                    pressurePinVoltage, pressureSensorVoltage, pressureMPa, pressurePsi);
    } else {
      Serial.printf("[Pressure] Pin: %.3f V | Sensor: %.3f V | invalid; sending null\n",
                    pressurePinVoltage, pressureSensorVoltage);
    }
    Serial.printf("[Diagnostics] Flow pulses: %lu | Wi-Fi RSSI: %d dBm | Uptime: %lu s\n",
                  static_cast<unsigned long>(windowPulseCount), WiFi.RSSI(),
                  currentTime / 1000UL);

    if (postReading(avgFlowRate, totalLitres, pressurePsi, pressureValid,
                    pressurePinVoltage, pressureSensorVoltage, windowPulseCount,
                    WiFi.RSSI(), static_cast<uint32_t>(currentTime / 1000UL), intervalSec)) {
      windowLitres = 0.0f;
      windowPulseCount = 0;
      lastSuccessfulSendTime = currentTime;
      lastAttemptTime = currentTime;
    } else if (WiFi.status() != WL_CONNECTED) {
      lastAttemptTime = currentTime - SEND_MS + 2000;
    } else {
      lastAttemptTime = currentTime;
    }
  }
}
