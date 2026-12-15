#!/usr/bin/env python3
"""
run_system.py
=============
One-command launcher for the rack microclimate system.

1. Finds the ESP32-S3 (YoloUNO) USB serial port (or uses --port).
2. Starts the local gateway (python -m gateway) connected to CoreIOT.
3. Opens the local SCADA page (http://localhost:5050) and, if given, the CoreIOT dashboard.
4. Stops the gateway cleanly on Ctrl+C so the COM port is released.

The CoreIOT token is read by the gateway from --token, COREIOT_TOKEN or gateway/.env.
"""

import argparse
import signal
import socket
import subprocess
import sys
import threading
import time
import webbrowser
from pathlib import Path
from typing import List, Optional

import serial.tools.list_ports

ROOT_DIR = Path(__file__).resolve().parent

LOCAL_WEB_HOST = "127.0.0.1"
LOCAL_WEB_PORT = 5050
LOCAL_WEB_URL = f"http://localhost:{LOCAL_WEB_PORT}"
STARTUP_TIMEOUT = 12.0

processes: List[subprocess.Popen] = []
is_shutting_down = False
shutdown_lock = threading.Lock()


def is_port_open(host: str, port: int) -> bool:
    """Check if TCP port is active and accepting connections."""
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.settimeout(0.5)
        return sock.connect_ex((host, port)) == 0


def detect_usb_serial_ports() -> List[serial.tools.list_ports_common.ListPortInfo]:
    """Scan and return all available COM / ttyUSB serial devices."""
    return list(serial.tools.list_ports.comports())


def find_best_esp32_port() -> Optional[str]:
    """Scan and match ESP32/CH340/CP210x hardware signatures."""
    ports = detect_usb_serial_ports()
    for p in ports:
        desc = (p.description or "").upper()
        hwid = (p.hwid or "").upper()
        if any(k in desc or k in hwid for k in ["ESP32", "CH340", "CP210", "UART", "USB SERIAL", "303A"]):
            return p.device
    if ports:
        return ports[0].device
    return None


def open_browser_when_ready(host: str, port: int, url: str, label: str) -> None:
    """Poll the TCP port and open the browser when the page is ready."""
    start_time = time.time()
    while time.time() - start_time < STARTUP_TIMEOUT:
        if is_shutting_down:
            return
        if is_port_open(host, port):
            print(f"[System Launcher] {label} is ready on port {port}. Opening: {url}")
            webbrowser.open(url)
            return
        time.sleep(0.3)
    print(f"[System Launcher Warning] {label} port {port} timed out after {STARTUP_TIMEOUT}s. Launch skipped.")


def launch_dashboards(no_browser: bool, dashboard_url: Optional[str]) -> None:
    """Open the local SCADA page and (optionally) the CoreIOT dashboard."""
    if no_browser:
        return
    threading.Thread(
        target=open_browser_when_ready,
        args=(LOCAL_WEB_HOST, LOCAL_WEB_PORT, LOCAL_WEB_URL, "Local SCADA Web Monitor"),
        daemon=True,
    ).start()
    if dashboard_url:
        print(f"[System Launcher] Opening CoreIOT dashboard: {dashboard_url}")
        webbrowser.open(dashboard_url)


def shutdown_handler(signum=None, frame=None):
    """Gracefully terminate the gateway process on Ctrl+C."""
    global is_shutting_down
    with shutdown_lock:
        if is_shutting_down:
            return
        is_shutting_down = True

    print("\n[System Launcher] Shutdown signal received. Stopping gateway...")
    for proc in reversed(processes):
        if proc.poll() is None:
            try:
                print(f"[System Launcher] Terminating PID {proc.pid}...")
                proc.terminate()
            except Exception as e:
                print(f"[System Launcher Warning] Error terminating PID {proc.pid}: {e}")

    start_wait = time.time()
    while time.time() - start_wait < 3.0:
        if all(p.poll() is not None for p in processes):
            break
        time.sleep(0.1)

    for proc in processes:
        if proc.poll() is None:
            try:
                proc.kill()
            except Exception:
                pass

    print("[System Launcher] Gateway stopped. Serial COM port released.")
    sys.exit(0)


def main():
    parser = argparse.ArgumentParser(description="Rack microclimate system launcher (ESP32-S3 + local gateway + CoreIOT)")
    parser.add_argument("--port", "-p", default=None, help="Serial COM port of the ESP32-S3 (default: auto-detect)")
    parser.add_argument("--baud", "-b", type=int, default=115200, help="UART baud rate (default: 115200)")
    parser.add_argument("--token", default=None, help="CoreIOT device token (default: COREIOT_TOKEN / gateway/.env)")
    parser.add_argument("--esp32-ip", default=None, help="ESP32-S3 Wi-Fi IP for OTA (default: read from telemetry)")
    parser.add_argument("--device-api", action="store_true", help="Use the Device API instead of the Gateway API")
    parser.add_argument("--dashboard-url", default=None, help="CoreIOT dashboard URL to open in the browser")
    parser.add_argument("--no-browser", action="store_true", help="Do not open any browser window")
    args = parser.parse_args()

    signal.signal(signal.SIGINT, shutdown_handler)
    signal.signal(signal.SIGTERM, shutdown_handler)

    print("=" * 70)
    print("RACK MICROCLIMATE SYSTEM - LAUNCHER")
    print("=" * 70)

    detected_port = args.port or find_best_esp32_port()
    ports_list = detect_usb_serial_ports()
    print("[Hardware Info] Available USB serial ports:")
    if ports_list:
        for p in ports_list:
            selected_marker = " <-- [SELECTED]" if p.device == detected_port else ""
            print(f"  * {p.device:<10} | {p.description} {selected_marker}")
    else:
        print("  * No serial device found. Check the ESP32-S3 USB cable.")
    target_port = detected_port or ("COM3" if sys.platform == "win32" else "/dev/ttyUSB0")
    print(f" -> UART port      : {target_port} @ {args.baud} baud")
    print(f" -> Local SCADA UI : {LOCAL_WEB_URL}")
    print("=" * 70)

    gw_cmd = [sys.executable, "-m", "gateway", "--port", target_port, "--baud", str(args.baud)]
    gw_cmd.append("--device-api" if args.device_api else "--gateway-api")
    if args.token:
        gw_cmd.extend(["--token", args.token])
    if args.esp32_ip:
        gw_cmd.extend(["--esp32-ip", args.esp32_ip])

    print("[System Launcher] Starting local gateway...")
    gw_proc = subprocess.Popen(gw_cmd, cwd=str(ROOT_DIR))
    processes.append(gw_proc)

    launch_dashboards(no_browser=args.no_browser, dashboard_url=args.dashboard_url)

    print("[System Launcher] Running. Press Ctrl+C to stop.\n")
    try:
        while True:
            exit_code = gw_proc.poll()
            if exit_code is not None:
                print(f"[System Launcher Warning] Gateway exited with return code {exit_code}.")
                shutdown_handler()
            time.sleep(1.0)
    except KeyboardInterrupt:
        shutdown_handler()


if __name__ == "__main__":
    main()
