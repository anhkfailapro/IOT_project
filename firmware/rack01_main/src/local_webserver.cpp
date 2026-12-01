// TODO [Guessing]: Member A implementation - no secrets in this file
#include "local_webserver.h"
#include <Arduino.h>
#include <ArduinoJson.h>
#include <WebServer.h>
#include <string.h>

static WebServer *s_server = nullptr;
static web_relay_cmd_cb_t s_relay_cb = nullptr;
static rack_web_status_t s_status = {false, 0.0f, 0.0f, 0, 0};

static bool checkAuth() {
    if (!s_server) {
        return false;
    }
    if (!s_server->authenticate(WEBUI_AUTH_USER, WEBUI_AUTH_PASS)) {
        s_server->requestAuthentication(BASIC_AUTH, "Rack01 Local Console");
        return false;
    }
    return true;
}

static const char *buildHtmlPage() {
    return R"HTML(<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>Rack01 Local Control</title>
<style>
body{font-family:sans-serif;max-width:520px;margin:32px auto;padding:0 16px;background:#f5f7fa;color:#1e293b}
.card{background:#fff;border:1px solid #cbd5e1;border-radius:8px;padding:16px;margin-bottom:16px}
.row{display:flex;justify-content:space-between;margin:8px 0}
button{padding:10px 16px;border:0;border-radius:6px;cursor:pointer;font-weight:600;margin-right:8px}
.on{background:#0f766e;color:#fff}
.off{background:#475569;color:#fff}
.refresh{background:#e2e8f0;color:#0f172a}
</style>
</head>
<body>
<h2>Rack01 Local Console (T07)</h2>
<div class="card">
  <div class="row"><span>Temperature</span><strong id="temp">--</strong></div>
  <div class="row"><span>Humidity</span><strong id="hum">--</strong></div>
  <div class="row"><span>Relay State</span><strong id="relay">--</strong></div>
  <div class="row"><span>Uptime</span><strong id="uptime">--</strong></div>
</div>
<div class="card">
  <button class="on" onclick="setRelay(1)">Relay ON</button>
  <button class="off" onclick="setRelay(0)">Relay OFF</button>
  <button class="refresh" onclick="loadStatus()">Refresh</button>
  <p id="msg"></p>
</div>
<script>
async function loadStatus(){
  const r = await fetch('/api/status');
  if (!r.ok) return;
  const d = await r.json();
  document.getElementById('temp').textContent = d.sensor_ok ? d.temperature.toFixed(1) + ' C' : 'N/A';
  document.getElementById('hum').textContent = d.sensor_ok ? d.humidity.toFixed(1) + ' %RH' : 'N/A';
  document.getElementById('relay').textContent = d.relay_state ? 'ON (1)' : 'OFF (0)';
  document.getElementById('uptime').textContent = d.uptime_sec + ' s';
}
async function setRelay(state){
  const r = await fetch('/api/relay', {
    method: 'POST',
    headers: {'Content-Type': 'application/json'},
    body: JSON.stringify({state: state})
  });
  const d = await r.json();
  document.getElementById('msg').textContent = d.ok ? ('Updated relay=' + d.relay_state) : 'Command failed';
  loadStatus();
}
loadStatus();
setInterval(loadStatus, 3000);
</script>
</body>
</html>)HTML";
}

static void handleRoot() {
    if (!checkAuth() || !s_server) {
        return;
    }
    s_server->send(200, "text/html; charset=utf-8", buildHtmlPage());
}

static void handleApiStatus() {
    if (!checkAuth() || !s_server) {
        return;
    }
    JsonDocument doc;
    doc["sensor_ok"] = s_status.sensor_ok;
    doc["temperature"] = s_status.temperature;
    doc["humidity"] = s_status.humidity;
    doc["relay_state"] = s_status.relay_state;
    doc["uptime_sec"] = s_status.uptime_sec;

    String out;
    serializeJson(doc, out);
    s_server->send(200, "application/json", out);
}

static void handleApiRelay() {
    if (!checkAuth() || !s_server) {
        return;
    }
    if (s_server->method() != HTTP_POST) {
        s_server->send(405, "application/json", "{\"ok\":false,\"error\":\"method_not_allowed\"}");
        return;
    }

    JsonDocument req;
    DeserializationError err = deserializeJson(req, s_server->arg("plain"));
    if (err || !req["state"].is<int>()) {
        s_server->send(400, "application/json", "{\"ok\":false,\"error\":\"invalid_payload\"}");
        return;
    }

    uint8_t target = (req["state"].as<int>() != 0) ? 1 : 0;
    uint8_t actual = s_status.relay_state;
    bool ok = false;

    if (s_relay_cb) {
        ok = s_relay_cb(target, &actual);
    } else {
#if defined(USE_MOCK_HARDWARE) && (USE_MOCK_HARDWARE == 1)
        actual = target;
        ok = true;
#endif
    }

    s_status.relay_state = actual;

    JsonDocument resp;
    resp["ok"] = ok;
    resp["relay_state"] = actual;
    String out;
    serializeJson(resp, out);
    s_server->send(ok ? 200 : 500, "application/json", out);
}

bool localWebserverInit(uint16_t port, web_relay_cmd_cb_t on_relay_cmd) {
    s_relay_cb = on_relay_cmd;
    if (s_server) {
        delete s_server;
        s_server = nullptr;
    }
    s_server = new WebServer(port);
    s_server->on("/", HTTP_GET, handleRoot);
    s_server->on("/api/status", HTTP_GET, handleApiStatus);
    s_server->on("/api/relay", HTTP_POST, handleApiRelay);
    s_server->begin();
    Serial.printf("[T07] Webserver started on port %u with auth\n", port);
    return true;
}

void localWebserverLoop() {
    if (s_server) {
        s_server->handleClient();
    }
}

void localWebserverUpdateStatus(const rack_web_status_t *status) {
    if (!status) {
        return;
    }
    memcpy(&s_status, status, sizeof(rack_web_status_t));
}