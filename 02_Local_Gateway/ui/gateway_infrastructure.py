"""
gateway_infrastructure.py
=========================
Shared Industrial Infrastructure for Local IoT Gateway (T08, T10 - HCMUT IoT).
Designed according to industrial engineering standards:
1. OfflineBufferRepository: SQLite Write-Ahead Logging (WAL) persistent storage preventing data loss during network outages.
2. CommandQueue: Thread-safe asynchronous queue for non-blocking command dispatching.
3. EmbeddedWebMonitor: Lightweight HTTP server hosting the Keen Dashboards Local Monitor UI and REST API.
All components strictly use English and contain zero icons or emojis.
"""

import http.server
import json
import logging
import queue
import socketserver
import sqlite3
import sys
import threading
import time
import urllib.parse
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Tuple

logger = logging.getLogger("GatewayInfrastructure")

HTML_DASHBOARD = """<!DOCTYPE html>
<html lang="en">
<head>
    <meta charset="UTF-8">
    <meta name="viewport" content="width=device-width, initial-scale=1.0">
    <title>Network Rack Microclimate Station</title>
    <style>
        * {
            box-sizing: border-box;
            margin: 0;
            padding: 0;
        }

        body {
            background-color: #f4f6f9;
            color: #1f2937;
            font-family: "Segoe UI", Roboto, Helvetica, Arial, sans-serif;
            padding: 18px;
        }

        .shell {
            margin: 0 auto;
            max-width: 1220px;
        }

        /* Header strip */
        .header-bar {
            align-items: center;
            background-color: #111827;
            border-radius: 8px;
            color: #f9fafb;
            display: flex;
            flex-wrap: wrap;
            gap: 12px;
            justify-content: space-between;
            margin-bottom: 16px;
            padding: 14px 20px;
        }

        .brand-box h1 {
            font-size: 16px;
            font-weight: 700;
            letter-spacing: 0.4px;
        }

        .brand-box span {
            color: #9ca3af;
            font-size: 12px;
        }

        .chip-group {
            display: flex;
            flex-wrap: wrap;
            gap: 8px;
        }

        .chip {
            background-color: #1f2937;
            border: 1px solid #374151;
            border-radius: 6px;
            color: #e5e7eb;
            font-size: 11px;
            font-weight: 700;
            padding: 5px 10px;
            text-transform: uppercase;
        }

        .chip-ok {
            background-color: #065f46;
            border-color: #047857;
            color: #d1fae5;
        }

        .chip-warn {
            background-color: #92400e;
            border-color: #b45309;
            color: #fef3c7;
        }

        .chip-alert {
            background-color: #991b1b;
            border-color: #dc2626;
            color: #fee2e2;
        }

        #alert-strip {
            background-color: #dc2626;
            border-radius: 8px;
            color: #ffffff;
            display: none;
            font-size: 13px;
            font-weight: 700;
            margin-bottom: 16px;
            padding: 11px 16px;
            text-align: center;
        }

        /* Asymmetric 2-column layout */
        .workspace {
            display: grid;
            gap: 16px;
            grid-template-columns: 1.6fr 1fr;
            align-items: start;
        }

        @media (max-width: 920px) {
            .workspace {
                grid-template-columns: 1fr;
            }
        }

        .left-stack, .right-stack {
            display: flex;
            flex-direction: column;
            gap: 16px;
        }

        .card {
            background-color: #ffffff;
            border: 1px solid #e5e7eb;
            border-radius: 8px;
            box-shadow: 0 1px 2px rgba(0, 0, 0, 0.04);
            padding: 16px 18px;
        }

        .card-top {
            align-items: center;
            border-bottom: 1px solid #f1f5f9;
            display: flex;
            justify-content: space-between;
            margin-bottom: 14px;
            padding-bottom: 8px;
            gap: 8px;
            flex-wrap: wrap;
        }

        .card-top h2 {
            color: #374151;
            font-size: 12px;
            font-weight: 700;
            letter-spacing: 0.5px;
            text-transform: uppercase;
        }

        .pair-grid {
            display: grid;
            gap: 12px;
            grid-template-columns: 1fr 1fr;
        }

        @media (max-width: 540px) {
            .pair-grid {
                grid-template-columns: 1fr;
            }
        }

        .kpi {
            background-color: #f8fafc;
            border: 1px solid #e2e8f0;
            border-radius: 7px;
            padding: 14px;
        }

        .kpi-name {
            color: #64748b;
            font-size: 11px;
            font-weight: 700;
            text-transform: uppercase;
        }

        .kpi-num {
            color: #0f172a;
            font-size: 28px;
            font-weight: 700;
            margin: 6px 0 2px;
        }

        .kpi-unit {
            color: #64748b;
            font-size: 13px;
            font-weight: 500;
        }

        .kpi-hint {
            color: #64748b;
            font-size: 11px;
        }

        .margin-bar {
            background-color: #ecfdf5;
            border: 1px solid #a7f3d0;
            border-radius: 6px;
            color: #065f46;
            display: flex;
            font-size: 12px;
            font-weight: 600;
            justify-content: space-between;
            margin-top: 12px;
            padding: 9px 12px;
        }

        .margin-bar.warn {
            background-color: #fffbeb;
            border-color: #fde68a;
            color: #92400e;
        }

        .margin-bar.alert {
            background-color: #fef2f2;
            border-color: #fecaca;
            color: #991b1b;
        }

        .fan-top {
            align-items: baseline;
            display: flex;
            justify-content: space-between;
            margin-bottom: 6px;
        }

        .fan-big {
            color: #0369a1;
            font-size: 30px;
            font-weight: 700;
        }

        input[type="range"] {
            accent-color: #0284c7;
            cursor: pointer;
            margin: 8px 0 14px;
            width: 100%;
        }

        .fan-actions {
            display: grid;
            gap: 8px;
            grid-template-columns: repeat(4, 1fr);
        }

        button {
            background-color: #f1f5f9;
            border: 1px solid #cbd5e1;
            border-radius: 6px;
            color: #1e293b;
            cursor: pointer;
            font-size: 11px;
            font-weight: 700;
            padding: 8px 6px;
            text-transform: uppercase;
        }

        button:hover {
            background-color: #e2e8f0;
        }

        button.auto-btn {
            background-color: #64748b;
            border-color: #475569;
            color: #f8fafc;
        }

        button.auto-btn:hover {
            background-color: #475569;
        }

        button.auto-btn.active {
            background-color: #059669;
            border-color: #047857;
            color: #ffffff;
        }

        button.auto-btn.active:hover {
            background-color: #047857;
        }

        button.ota-btn {
            background-color: #1d4ed8;
            border-color: #1e40af;
            color: #ffffff;
        }

        button.ota-btn:hover {
            background-color: #1e40af;
        }

        .ai-row {
            display: flex;
            flex-direction: column;
            gap: 10px;
        }

        .ai-item {
            align-items: center;
            background-color: #f8fafc;
            border: 1px solid #e2e8f0;
            border-radius: 6px;
            display: flex;
            justify-content: space-between;
            padding: 11px 13px;
        }

        .ai-item .label {
            color: #475569;
            font-size: 12px;
            font-weight: 600;
        }

        .ai-item .val {
            color: #0f172a;
            font-size: 15px;
            font-weight: 700;
        }

        .log-card {
            margin-top: 16px;
        }

        .log-actions {
            display: flex;
            gap: 8px;
            flex-wrap: wrap;
        }

        .log-stream {
            background-color: #0f172a;
            border-radius: 6px;
            color: #e2e8f0;
            font-family: Consolas, "Courier New", monospace;
            font-size: 12px;
            height: 165px;
            list-style: none;
            overflow-y: auto;
            padding: 10px 14px;
        }

        .log-stream li {
            border-bottom: 1px solid rgba(148, 163, 184, 0.14);
            padding: 4px 0;
        }

        .foot {
            color: #6b7280;
            font-size: 11px;
            margin-top: 14px;
            text-align: center;
        }
    </style>
</head>
<body>
    <div class="shell">
        <div class="header-bar">
            <div class="brand-box">
                <h1>NETWORK RACK MICROCLIMATE STATION</h1>
                <span>DHT20 + Dew-Point Condensation + Cooling Fan + Edge AI</span>
            </div>
            <div class="chip-group">
                <span id="chip-mode" class="chip">GW: INIT</span>
                <span id="chip-cloud" class="chip chip-warn">COREIOT: OFFLINE</span>
                <span id="chip-node" class="chip">NODE: WAITING</span>
                <span id="chip-buf" class="chip">BUFFER: 0</span>
            </div>
        </div>

        <div id="alert-strip">
            CONDENSATION / MICROCLIMATE HAZARD: RACK TEMPERATURE OR DEW-POINT SPREAD OUT OF SAFE RANGE
        </div>

        <div class="workspace">
            <div class="left-stack">
                <div class="card">
                    <div class="card-top">
                        <h2>Rack Thermal &amp; Humidity</h2>
                        <span id="chip-env" class="chip chip-ok">SAFE</span>
                    </div>
                    <div class="pair-grid">
                        <div class="kpi">
                            <div class="kpi-name">Rack Temperature</div>
                            <div class="kpi-num"><span id="v-temp">--.-</span> <span class="kpi-unit">&deg;C</span></div>
                            <div class="kpi-hint">Alert &ge; 33.0&deg;C | Clear &le; 32.0&deg;C</div>
                        </div>
                        <div class="kpi">
                            <div class="kpi-name">Relative Humidity</div>
                            <div class="kpi-num"><span id="v-humi">--.-</span> <span class="kpi-unit">%RH</span></div>
                            <div class="kpi-hint">Watch &ge; 80% | Alert &ge; 85%</div>
                        </div>
                    </div>
                </div>

                <div class="card">
                    <div class="card-top">
                        <h2>Dew-Point &amp; Condensation Margin</h2>
                        <span id="v-fw" class="chip">FW v1.0.1</span>
                    </div>
                    <div class="pair-grid">
                        <div class="kpi">
                            <div class="kpi-name">Dew Point (Td)</div>
                            <div class="kpi-num"><span id="v-dew">--.-</span> <span class="kpi-unit">&deg;C</span></div>
                            <div class="kpi-hint">Magnus-Tetens calculation</div>
                        </div>
                        <div class="kpi">
                            <div class="kpi-name">Dew Spread (T - Td)</div>
                            <div class="kpi-num"><span id="v-spread">--.-</span> <span class="kpi-unit">&deg;C</span></div>
                            <div class="kpi-hint">Condensation risk &le; 2.5&deg;C</div>
                        </div>
                    </div>
                    <div id="margin-strip" class="margin-bar">
                        <span id="margin-text">Condensation Margin: Safe</span>
                        <span id="margin-status">NORMAL</span>
                    </div>
                </div>
            </div>

            <div class="right-stack">
                <div class="card">
                    <div class="card-top">
                        <h2>Cooling Fan Control</h2>
                        <span class="chip">DUTY</span>
                    </div>
                    <div class="fan-top">
                        <span class="kpi-name">Fan Speed</span>
                        <span class="fan-big"><span id="v-fan">0</span>%</span>
                    </div>
                    <input type="range" id="fan-range" min="0" max="100" step="5" value="0"
                           oninput="previewFan(this.value)" onchange="postFanSpeed(Number(this.value))">
                    <div class="fan-actions">
                        <button onclick="postFanSpeed(0)">0%</button>
                        <button onclick="postFanSpeed(50)">50%</button>
                        <button onclick="postFanSpeed(100)">100%</button>
                        <button id="btn-auto" class="auto-btn" onclick="toggleAutoFan()">AUTO: OFF</button>
                    </div>
                </div>

                <div class="card">
                    <div class="card-top">
                        <h2>Edge Anomaly Inference</h2>
                        <span class="chip">ML</span>
                    </div>
                    <div class="ai-row">
                        <div class="ai-item">
                            <span class="label">TinyML Risk (ESP32-S3)</span>
                            <span class="val" id="v-tinyml">0.0%</span>
                        </div>
                        <div class="ai-item">
                            <span class="label">Isolation Forest State</span>
                            <span class="val" id="v-anom">NORMAL</span>
                        </div>
                        <div class="ai-item">
                            <span class="label">Anomaly Score</span>
                            <span class="val" id="v-score">0.00</span>
                        </div>
                    </div>
                </div>
            </div>
        </div>

        <div class="card log-card">
            <div class="card-top">
                <h2>Station Telemetry &amp; Command Log</h2>
                <div class="log-actions">
                    <button id="btn-ota-trigger" class="ota-btn" onclick="triggerManualOta()">Load / Run OTA</button>
                    <button onclick="wipeLog()">Clear</button>
                </div>
            </div>
            <ul id="log-list" class="log-stream">
                <li>[Ready] Local microclimate station listening on /api/telemetry, /api/control, and /api/ota/trigger.</li>
            </ul>
        </div>

        <div class="card log-card">
            <div class="card-top">
                <h2>Persisted Event Log (SQLite)</h2>
                <div class="log-actions">
                    <button onclick="clearEventView()">Clear View</button>
                    <button onclick="refreshEvents(true)">Refresh Events</button>
                </div>
            </div>
            <ul id="event-list" class="log-stream">
                <li>[Ready] Waiting for persisted events from /api/events...</li>
            </ul>
        </div>

        <div class="foot">
            Smart Microclimate Monitoring and Anomaly Detection for Network Racks &bull; Local Monitor :5050
        </div>
    </div>

    <script>
        let prevStamp = 0;
        let autoFanEnabled = false;
        let autoHoldUntil = 0;
        let lastEventsSignature = "";

        function setAutoFanState(enabled) {
            autoFanEnabled = Boolean(enabled);
            const btn = document.getElementById("btn-auto");
            if (!btn) return;
            if (autoFanEnabled) {
                btn.textContent = "AUTO: ON";
                btn.className = "auto-btn active";
            } else {
                btn.textContent = "AUTO: OFF";
                btn.className = "auto-btn";
            }
        }

        function pushLog(msg) {
            const list = document.getElementById("log-list");
            if (!list) return;
            const li = document.createElement("li");
            li.textContent = "[" + new Date().toLocaleTimeString() + "] " + msg;
            list.appendChild(li);
            while (list.children.length > 60) {
                list.removeChild(list.firstChild);
            }
            list.scrollTop = list.scrollHeight;
        }

        function wipeLog() {
            const list = document.getElementById("log-list");
            if (list) list.innerHTML = "";
        }

        function clearEventView() {
            const el = document.getElementById("event-list");
            lastEventsSignature = "__CLEARED__";
            if (el) {
                el.innerHTML = "<li>[Cleared] Event view cleared. Click Refresh Events to reload from SQLite.</li>";
            }
        }

        function previewFan(v) {
            autoHoldUntil = 0;
            setAutoFanState(false);
            document.getElementById("v-fan").textContent = v;
        }

        async function postFanSpeed(speed) {
            const numSpeed = Number(speed);
            if (numSpeed === -1) {
                autoHoldUntil = Date.now() + 5000;
                setAutoFanState(true);
            } else {
                autoHoldUntil = 0;
                setAutoFanState(false);
            }
            const body = { fan_speed: numSpeed };
            try {
                const res = await fetch("/api/control", {
                    method: "POST",
                    headers: { "Content-Type": "application/json" },
                    body: JSON.stringify(body)
                });
                const out = await res.json();
                if (res.ok) {
                    pushLog("Command sent: " + JSON.stringify(body));
                    refreshData();
                    refreshEvents(true);
                } else {
                    pushLog("Command rejected: " + (out.error || "error"));
                }
            } catch (e) {
                pushLog("Control request failed: " + e);
            }
        }

        function toggleAutoFan() {
            if (autoFanEnabled) {
                postFanSpeed(0);
            } else {
                postFanSpeed(-1);
            }
        }

        async function triggerManualOta() {
            const btn = document.getElementById("btn-ota-trigger");
            if (btn) btn.disabled = true;
            try {
                const res = await fetch("/api/ota/trigger", {
                    method: "POST",
                    headers: { "Content-Type": "application/json" },
                    body: JSON.stringify({})
                });
                const out = await res.json();
                if (res.ok && out.ok !== false) {
                    pushLog("OTA triggered: " + (out.message || "started") + " | FW=" + (out.current_fw || "1.0.1") + " | Wi-Fi=" + (out.wifi_status || "UNKNOWN"));
                } else {
                    pushLog("OTA trigger notice: " + (out.message || out.error || "unavailable"));
                }
                refreshEvents(true);
            } catch (e) {
                pushLog("OTA trigger failed: " + e);
            } finally {
                if (btn) btn.disabled = false;
            }
        }

        async function refreshEvents(forceRender = false) {
            const el = document.getElementById("event-list");
            if (!el) return;
            try {
                const res = await fetch("/api/events?limit=40", { cache: "no-store" });
                if (!res.ok) return;
                const rows = await res.json();
                if (!Array.isArray(rows)) return;

                const ordered = rows.slice().reverse();
                const sig = ordered.map(ev => `${ev.id || ""}|${ev.timestamp || ""}|${ev.message || ""}`).join("||");
                if (!forceRender && sig === lastEventsSignature) {
                    return;
                }
                lastEventsSignature = sig;

                const frag = document.createDocumentFragment();
                if (ordered.length === 0) {
                    const li = document.createElement("li");
                    li.textContent = "[Empty] No persisted events in SQLite.";
                    frag.appendChild(li);
                } else {
                    ordered.forEach(ev => {
                        const li = document.createElement("li");
                        const dt = new Date((ev.timestamp || 0) * 1000).toLocaleTimeString();
                        li.textContent = "[" + dt + "] [" + (ev.severity || "INFO") + "] [" + (ev.category || "SYSTEM") + "] " + (ev.message || "");
                        frag.appendChild(li);
                    });
                }
                el.replaceChildren(frag);
                el.scrollTop = el.scrollHeight;
            } catch (_) {}
        }

        async function refreshData() {
            try {
                const res = await fetch("/api/telemetry", { cache: "no-store" });
                if (!res.ok) return;
                const d = await res.json();

                if (d.gateway_type) {
                    document.getElementById("chip-mode").textContent = "GW: " + d.gateway_type;
                }

                const cloudChip = document.getElementById("chip-cloud");
                if (d.cloud_connected) {
                    cloudChip.textContent = "COREIOT: CONNECTED";
                    cloudChip.className = "chip chip-ok";
                } else {
                    cloudChip.textContent = "COREIOT: OFFLINE";
                    cloudChip.className = "chip chip-warn";
                }

                const nowSec = Math.floor(Date.now() / 1000);
                const seen = Number(d.last_seen || 0);
                const nodeChip = document.getElementById("chip-node");
                if (seen > 0 && (nowSec - seen) < 8) {
                    nodeChip.textContent = "NODE: ONLINE";
                    nodeChip.className = "chip chip-ok";
                } else {
                    nodeChip.textContent = "NODE: OFFLINE";
                    nodeChip.className = "chip";
                }

                const bufCnt = Number(d.buffer_count || 0);
                const bufChip = document.getElementById("chip-buf");
                bufChip.textContent = "BUFFER: " + bufCnt;
                bufChip.className = bufCnt > 0 ? "chip chip-warn" : "chip";

                const t = Number(d.temperature ?? d.temp);
                const h = Number(d.humidity ?? d.humi);
                const td = Number(d.dew_point);
                const sp = Number(d.dew_spread);
                const fan = Number(d.fan_speed ?? 0);
                const riskRaw = Number(d.tinyml_risk ?? 0);
                const riskPct = riskRaw <= 1.0 ? riskRaw * 100.0 : riskRaw;
                const anom = Number(d.is_anomaly ?? 0);
                const score = Number(d.anomaly_score ?? 0.0);
                const fwVer = d.fw_version || "1.0.1";

                const manualHold = Date.now() < autoHoldUntil;
                const isAuto = manualHold || (fan === -1) || (d.fan_mode === "AUTO");
                setAutoFanState(isAuto);

                document.getElementById("v-temp").textContent = Number.isFinite(t) ? t.toFixed(1) : "--.-";
                document.getElementById("v-humi").textContent = Number.isFinite(h) ? h.toFixed(1) : "--.-";
                document.getElementById("v-dew").textContent = Number.isFinite(td) ? td.toFixed(1) : "--.-";
                document.getElementById("v-spread").textContent = Number.isFinite(sp) ? sp.toFixed(1) : "--.-";
                document.getElementById("v-fan").textContent = isAuto ? "AUTO" : (Number.isFinite(fan) ? Math.round(fan) : 0);
                document.getElementById("v-fw").textContent = "FW v" + fwVer;

                const slider = document.getElementById("fan-range");
                if (document.activeElement !== slider && fan >= 0) {
                    slider.value = Math.min(100, Math.max(0, Math.round(fan)));
                }

                document.getElementById("v-tinyml").textContent = Number.isFinite(riskPct) ? riskPct.toFixed(1) + "%" : "0.0%";
                document.getElementById("v-anom").textContent = anom === 1 ? "ANOMALY" : "NORMAL";
                document.getElementById("v-score").textContent = Number.isFinite(score) ? score.toFixed(2) : "0.00";

                const hasEnvData = Number.isFinite(t) && Number.isFinite(h) && Number.isFinite(sp) &&
                                   !(t === 0 && h === 0 && sp === 0 && seen === 0);
                const alertFlag = (anom === 1) || (riskPct >= 70) ||
                                  (hasEnvData && (t >= 33.0 || h >= 85.0 || sp <= 2.5));
                const warnFlag = !alertFlag && ((riskPct >= 40) ||
                                 (hasEnvData && (h >= 80.0 || sp <= 3.5)));

                const strip = document.getElementById("alert-strip");
                const envChip = document.getElementById("chip-env");
                const mBar = document.getElementById("margin-strip");
                const mText = document.getElementById("margin-text");
                const mStat = document.getElementById("margin-status");

                if (alertFlag) {
                    strip.style.display = "block";
                    envChip.textContent = "HAZARD";
                    envChip.className = "chip chip-alert";
                    mBar.className = "margin-bar alert";
                    mText.textContent = "Condensation Margin: Low / Hazard";
                    mStat.textContent = "ALERT";
                } else if (warnFlag) {
                    strip.style.display = "none";
                    envChip.textContent = "WARNING";
                    envChip.className = "chip chip-warn";
                    mBar.className = "margin-bar warn";
                    mText.textContent = "Condensation Margin: Watch threshold";
                    mStat.textContent = "WARNING";
                } else {
                    strip.style.display = "none";
                    envChip.textContent = "SAFE";
                    envChip.className = "chip chip-ok";
                    mBar.className = "margin-bar";
                    mText.textContent = "Condensation Margin: Safe";
                    mStat.textContent = "NORMAL";
                }

                if (seen > 0 && seen !== prevStamp) {
                    prevStamp = seen;
                    pushLog(
                        "FW=" + fwVer + " | " +
                        "T=" + (Number.isFinite(t) ? t.toFixed(1) : "?") + "C | " +
                        "H=" + (Number.isFinite(h) ? h.toFixed(1) : "?") + "% | " +
                        "Td=" + (Number.isFinite(td) ? td.toFixed(1) : "?") + "C | " +
                        "Spread=" + (Number.isFinite(sp) ? sp.toFixed(1) : "?") + "C | " +
                        "Fan=" + (isAuto ? "AUTO" : (Math.round(fan) + "%")) + " | " +
                        "Risk=" + riskPct.toFixed(1) + "%"
                    );
                }
            } catch (_) {}
        }

        setInterval(refreshData, 500);
        setInterval(() => refreshEvents(false), 3000);
        refreshData();
        refreshEvents(true);
    </script>
</body>
</html>
"""


class OfflineBufferRepository:
    """
    SQLite database repository configured with Write-Ahead Logging (WAL) mode.
    Guarantees thread-safe access and zero data loss during network disconnection.
    """

    def __init__(self, db_file: Path):
        self.db_file = Path(db_file)
        self.lock = threading.Lock()
        self._init_db()

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self.db_file, timeout=30.0)
        conn.execute("PRAGMA busy_timeout=5000;")
        return conn

    def _init_db(self):
        with self.lock:
            conn = self._connect()
            try:
                conn.execute("PRAGMA journal_mode=WAL;")
                conn.execute("PRAGMA synchronous=NORMAL;")
                conn.execute("""
                    CREATE TABLE IF NOT EXISTS telemetry_buffer (
                        id INTEGER PRIMARY KEY AUTOINCREMENT,
                        payload TEXT NOT NULL,
                        timestamp REAL NOT NULL,
                        synced INTEGER DEFAULT 0
                    )
                """)
                conn.execute("""
                    CREATE TABLE IF NOT EXISTS event_log (
                        id INTEGER PRIMARY KEY AUTOINCREMENT,
                        category TEXT NOT NULL,
                        severity TEXT NOT NULL,
                        message TEXT NOT NULL,
                        meta_json TEXT,
                        timestamp REAL NOT NULL
                    )
                """)
                conn.commit()
            finally:
                conn.close()

    def insert(self, payload: dict, synced: int = 0):
        with self.lock:
            conn = self._connect()
            try:
                conn.execute(
                    "INSERT INTO telemetry_buffer (payload, timestamp, synced) VALUES (?, ?, ?)",
                    (json.dumps(payload), time.time(), int(synced)),
                )
                conn.commit()
            finally:
                conn.close()

    def insert_event(
        self,
        category: str,
        severity: str,
        message: str,
        meta: Optional[Dict[str, Any]] = None,
        timestamp: Optional[float] = None,
    ):
        ts = float(timestamp if timestamp is not None else time.time())
        meta_str = json.dumps(meta) if meta is not None else None
        with self.lock:
            conn = self._connect()
            try:
                conn.execute(
                    "INSERT INTO event_log (category, severity, message, meta_json, timestamp) VALUES (?, ?, ?, ?, ?)",
                    (str(category), str(severity), str(message), meta_str, ts),
                )
                conn.commit()
            finally:
                conn.close()

    def fetch_events(self, limit: int = 50) -> List[Dict[str, Any]]:
        safe_limit = max(1, min(500, int(limit)))
        with self.lock:
            conn = self._connect()
            try:
                cursor = conn.cursor()
                cursor.execute(
                    "SELECT id, category, severity, message, meta_json, timestamp FROM event_log ORDER BY id DESC LIMIT ?",
                    (safe_limit,),
                )
                rows = cursor.fetchall()
                result: List[Dict[str, Any]] = []
                for r_id, cat, sev, msg, meta_raw, ts in rows:
                    meta_obj: Optional[Dict[str, Any]] = None
                    if meta_raw:
                        try:
                            meta_obj = json.loads(meta_raw)
                        except Exception:
                            meta_obj = None
                    result.append({
                        "id": r_id,
                        "category": cat,
                        "severity": sev,
                        "message": msg,
                        "meta": meta_obj,
                        "timestamp": ts,
                    })
                return result
            finally:
                conn.close()

    def fetch_unsynced(self, limit: int = 50) -> List[Tuple[int, str]]:
        with self.lock:
            conn = self._connect()
            try:
                cursor = conn.cursor()
                cursor.execute(
                    "SELECT id, payload FROM telemetry_buffer WHERE synced = 0 ORDER BY id ASC LIMIT ?",
                    (limit,),
                )
                return cursor.fetchall()
            finally:
                conn.close()

    def mark_synced(self, record_ids: List[int]):
        if not record_ids:
            return
        with self.lock:
            conn = self._connect()
            try:
                placeholders = ",".join("?" * len(record_ids))
                conn.execute(
                    f"UPDATE telemetry_buffer SET synced = 1 WHERE id IN ({placeholders})",
                    record_ids,
                )
                conn.commit()
            finally:
                conn.close()

    def count_unsynced(self) -> int:
        with self.lock:
            conn = self._connect()
            try:
                cursor = conn.cursor()
                cursor.execute("SELECT COUNT(*) FROM telemetry_buffer WHERE synced = 0")
                row = cursor.fetchone()
                return row[0] if row else 0
            except Exception:
                return 0
            finally:
                conn.close()

    def purge_synced(self, older_than_days: float = 7.0) -> int:
        cutoff_time = time.time() - (older_than_days * 86400.0)
        with self.lock:
            conn = self._connect()
            try:
                cursor = conn.cursor()
                cursor.execute(
                    "DELETE FROM telemetry_buffer WHERE synced = 1 AND timestamp < ?",
                    (cutoff_time,),
                )
                deleted = cursor.rowcount
                conn.commit()
                return deleted
            except Exception:
                return 0
            finally:
                conn.close()


def create_web_handler(
    data_provider: Callable[[], Dict[str, Any]],
    command_consumer: Callable[[Dict[str, Any]], None],
    events_provider: Optional[Callable[[int], List[Dict[str, Any]]]] = None,
    ota_trigger_provider: Optional[Callable[[Optional[str], Optional[str]], Dict[str, Any]]] = None,
):
    """Factory creating an HTTP request handler for Local Monitor UI and REST API."""

    class LocalMonitorRequestHandler(http.server.BaseHTTPRequestHandler):
        def log_message(self, format, *args):
            pass

        def do_GET(self):
            parsed = urllib.parse.urlparse(self.path)
            path_only = parsed.path
            if path_only in ("/", "/index.html"):
                self.send_response(200)
                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.end_headers()
                self.wfile.write(HTML_DASHBOARD.encode("utf-8"))
            elif path_only == "/api/telemetry":
                self.send_response(200)
                self.send_header("Content-Type", "application/json; charset=utf-8")
                self.send_header("Access-Control-Allow-Origin", "*")
                self.end_headers()
                snapshot = data_provider()
                self.wfile.write(json.dumps(snapshot).encode("utf-8"))
            elif path_only == "/api/events":
                qs = urllib.parse.parse_qs(parsed.query)
                limit_val = 40
                if "limit" in qs and qs["limit"]:
                    try:
                        limit_val = int(qs["limit"][0])
                    except ValueError:
                        limit_val = 40
                events = events_provider(limit_val) if events_provider else []
                self.send_response(200)
                self.send_header("Content-Type", "application/json; charset=utf-8")
                self.send_header("Access-Control-Allow-Origin", "*")
                self.end_headers()
                self.wfile.write(json.dumps(events).encode("utf-8"))
            else:
                self.send_response(404)
                self.end_headers()

        def do_POST(self):
            parsed = urllib.parse.urlparse(self.path)
            path_only = parsed.path
            content_len = int(self.headers.get("Content-Length", 0))
            body = self.rfile.read(content_len) if content_len > 0 else b""

            if path_only == "/api/control":
                try:
                    cmd = json.loads(body.decode("utf-8"))
                    command_consumer(cmd)
                    self.send_response(200)
                    self.send_header("Content-Type", "application/json; charset=utf-8")
                    self.send_header("Access-Control-Allow-Origin", "*")
                    self.end_headers()
                    self.wfile.write(json.dumps({"status": "success", "command": cmd}).encode("utf-8"))
                except Exception as err:
                    self.send_response(400)
                    self.send_header("Content-Type", "application/json; charset=utf-8")
                    self.end_headers()
                    self.wfile.write(json.dumps({"error": str(err)}).encode("utf-8"))
            elif path_only == "/api/ota/trigger":
                if not ota_trigger_provider:
                    self.send_response(501)
                    self.send_header("Content-Type", "application/json; charset=utf-8")
                    self.end_headers()
                    self.wfile.write(json.dumps({"ok": False, "error": "OTA trigger not configured"}).encode("utf-8"))
                    return
                fw_title = None
                fw_version = None
                if body:
                    try:
                        payload_obj = json.loads(body.decode("utf-8"))
                        if isinstance(payload_obj, dict):
                            fw_title = payload_obj.get("fw_title") or payload_obj.get("title")
                            fw_version = payload_obj.get("fw_version") or payload_obj.get("version")
                    except Exception:
                        pass
                result = ota_trigger_provider(fw_title, fw_version)
                status_code = 200 if result.get("ok") else 409
                self.send_response(status_code)
                self.send_header("Content-Type", "application/json; charset=utf-8")
                self.send_header("Access-Control-Allow-Origin", "*")
                self.end_headers()
                self.wfile.write(json.dumps(result).encode("utf-8"))
            else:
                self.send_response(404)
                self.end_headers()

    return LocalMonitorRequestHandler


class EmbeddedWebMonitor:
    """Embedded HTTP server hosting the local monitoring station dashboard (T10)."""

    def __init__(self, host: str = "0.0.0.0", port: int = 5050):
        self.host = host
        self.port = port
        self.server: Optional[socketserver.TCPServer] = None
        self.thread: Optional[threading.Thread] = None

    def start(
        self,
        data_provider: Callable[[], Dict[str, Any]],
        command_consumer: Callable[[Dict[str, Any]], None],
        events_provider: Optional[Callable[[int], List[Dict[str, Any]]]] = None,
        ota_trigger_provider: Optional[Callable[[Optional[str], Optional[str]], Dict[str, Any]]] = None,
    ):
        handler_cls = create_web_handler(
            data_provider,
            command_consumer,
            events_provider=events_provider,
            ota_trigger_provider=ota_trigger_provider,
        )
        socketserver.TCPServer.allow_reuse_address = True
        try:
            self.server = socketserver.TCPServer((self.host, self.port), handler_cls)
            self.port = self.server.server_address[1]
            self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
            self.thread.start()
            print(f"[Web Monitor UI] Local Dashboard running at: http://localhost:{self.port}")
        except Exception as err:
            print(f"[Web Monitor UI] Failed to start HTTP server on port {self.port}: {err}")

    def stop(self):
        if self.server:
            self.server.shutdown()
            self.server.server_close()
            self.server = None