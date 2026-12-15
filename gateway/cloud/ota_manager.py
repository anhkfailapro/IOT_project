"""Firmware OTA: CoreIOT package assignment -> download -> checksum -> espota flash."""

import hashlib
import json
import os
import shutil
import subprocess
import sys
import threading
import time
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Any, Dict, Optional, Tuple

from ..config import DATA_DIR, GATEWAY_DIR, TELEMETRY_TOPIC


class OtaMixin:
    """OTA update flow (used by LocalHardwareGateway)."""

    def _get_device_fw_and_wifi_status(self) -> Tuple[str, str]:
        """Return (current_firmware, wifi_status) safely from telemetry and gateway state."""
        with self.telemetry_lock:
            snap = dict(self.latest_telemetry)
            cur_fw = (
                snap.get("fw_version")
                or snap.get("firmware")
                or self.current_fw_version
                or "1.0.1"
            )
            esp_ip = snap.get("ip") or snap.get("wifi_ip") or self.esp32_ip
            if esp_ip and str(esp_ip).strip().lower() not in ("", "none", "0.0.0.0"):
                wifi_state = f"CONNECTED ({esp_ip})"
            elif snap.get("wifi_connected") or snap.get("wifi") is True:
                wifi_state = "CONNECTED (NO_IP)"
            else:
                wifi_state = "DISCONNECTED / NO_IP"
        return str(cur_fw), wifi_state

    # --- CoreIOT Web OTA Handlers ---
    def handle_ota_attributes(self, shared: Dict[str, Any]):
        """Detect and handle firmware packages assigned from Web CoreIOT/ThingsBoard."""
        fw_title = shared.get("fw_title")
        fw_version = shared.get("fw_version")
        if not fw_title or not fw_version:
            return
        cur_fw, wifi_state = self._get_device_fw_and_wifi_status()
        if str(fw_version) == str(self.current_fw_version):
            return
        if self.ota_updating:
            print(
                f"[CoreIOT OTA] Update already running. Skipping {fw_title} v{fw_version} "
                f"(current_fw={cur_fw}, wifi_status={wifi_state})."
            )
            return

        print("\n=======================================================")
        print("[CoreIOT Web OTA] New firmware package assigned from Web UI!")
        print(f"Current FW : {cur_fw} | Wi-Fi Status: {wifi_state}")
        print(f"Target FW  : {fw_title} v{fw_version} | Size: {shared.get('fw_size')} bytes")
        print(f"Checksum   : {shared.get('fw_checksum')} ({shared.get('fw_checksum_algorithm')})")
        print("=======================================================\n")

        self._pending_ota_pkg = (str(fw_title), str(fw_version), dict(shared))

        if self.ota_startup_delay_sec > 0:
            if self._ota_delay_timer is not None:
                self._ota_delay_timer.cancel()
            print(
                f"[CoreIOT OTA] Waiting {self.ota_startup_delay_sec:.0f}s before starting OTA "
                f"{fw_title} v{fw_version} (current_fw={cur_fw}, wifi_status={wifi_state})..."
            )
            self._ota_delay_timer = threading.Timer(
                self.ota_startup_delay_sec,
                self._run_pending_ota_if_idle,
            )
            self._ota_delay_timer.daemon = True
            self._ota_delay_timer.start()
        else:
            print(
                f"[CoreIOT OTA] Delay is 0 -> Holding {fw_title} v{fw_version} until manual trigger "
                f"(current_fw={cur_fw}, wifi_status={wifi_state})..."
            )

    def _run_pending_ota_if_idle(self):
        if self.ota_updating or not self._pending_ota_pkg:
            return
        fw_title, fw_version, shared = self._pending_ota_pkg
        cur_fw, wifi_state = self._get_device_fw_and_wifi_status()
        print(
            f"[CoreIOT OTA] Delay elapsed ({self.ota_startup_delay_sec:.0f}s). "
            f"Starting OTA {fw_title} v{fw_version} (current_fw={cur_fw}, wifi_status={wifi_state})..."
        )
        self._perform_ota_update(fw_title, fw_version, shared)

    def trigger_manual_ota(
        self, fw_title: Optional[str] = None, fw_version: Optional[str] = None
    ) -> Dict[str, Any]:
        """Trigger OTA update on demand (from Web UI button or /api/ota/trigger)."""
        cur_fw, wifi_state = self._get_device_fw_and_wifi_status()
        if self.ota_updating:
            return {
                "ok": False,
                "message": "OTA is already running.",
                "current_fw": cur_fw,
                "wifi_status": wifi_state,
            }

        if self._ota_delay_timer is not None:
            self._ota_delay_timer.cancel()
            self._ota_delay_timer = None

        pending_title, pending_ver, pending_shared = (
            self._pending_ota_pkg if self._pending_ota_pkg else ("yolo_firmware", "1.0.2", {})
        )
        target_title = str(fw_title or pending_title)
        target_ver = str(fw_version or pending_ver)
        shared = dict(pending_shared)
        shared.setdefault("fw_title", target_title)
        shared.setdefault("fw_version", target_ver)

        print(
            f"\n[CoreIOT OTA] Manual OTA triggered for {target_title} v{target_ver} "
            f"(current_fw={cur_fw}, wifi_status={wifi_state})"
        )
        threading.Thread(
            target=self._perform_ota_update,
            args=(target_title, target_ver, shared),
            daemon=True,
        ).start()
        return {
            "ok": True,
            "message": f"Started OTA {target_title} v{target_ver}",
            "current_fw": cur_fw,
            "wifi_status": wifi_state,
        }

    def _find_espota_script(self) -> Optional[str]:
        """Locate espota.py from PlatformIO or Arduino cache."""
        env_espota = os.environ.get("ESPOTA_PATH")
        if env_espota and os.path.isfile(env_espota):
            return env_espota

        pio_candidates = list(Path.home().glob(".platformio/**/espota.py"))
        if pio_candidates:
            return str(pio_candidates[0])

        for root in (Path.home() / "AppData" / "Local" / "Arduino15", Path.home() / ".arduino15", GATEWAY_DIR):
            if root.exists():
                for candidate in root.rglob("espota.py"):
                    return str(candidate)

        return shutil.which("espota.py")

    def _perform_ota_update(self, fw_title: str, fw_version: str, shared: Dict[str, Any]):
        """Download firmware from CoreIOT, verify checksum, and flash ESP32-S3 via ArduinoOTA."""
        self.ota_updating = True
        try:
            cur_fw, wifi_state = self._get_device_fw_and_wifi_status()
            print(
                f"[CoreIOT OTA] Step 1/4: Notifying CoreIOT: DOWNLOADING... "
                f"(current_fw={cur_fw}, wifi_status={wifi_state})"
            )
            self.mqtt_client.publish(
                TELEMETRY_TOPIC,
                json.dumps({
                    "current_fw_title": fw_title,
                    "current_fw_version": cur_fw,
                    "wifi_status": wifi_state,
                    "fw_state": "DOWNLOADING",
                }),
                qos=1,
            )
            self.buffer_repo.insert_event(
                category="OTA",
                severity="INFO",
                message=(
                    f"Downloading firmware {fw_title} v{fw_version} "
                    f"(current_fw={cur_fw}, wifi_status={wifi_state})"
                ),
                meta={
                    "fw_title": fw_title,
                    "fw_version": fw_version,
                    "current_fw": cur_fw,
                    "wifi_status": wifi_state,
                },
            )

            q_title = urllib.parse.quote(fw_title)
            q_ver = urllib.parse.quote(fw_version)
            if self.broker in ("localhost", "127.0.0.1"):
                download_url = f"http://{self.broker}:9090/api/v1/{self.token}/firmware?title={q_title}&version={q_ver}"
            else:
                download_url = f"https://{self.broker}/api/v1/{self.token}/firmware?title={q_title}&version={q_ver}"

            print(f"[CoreIOT OTA] Downloading firmware binary from: {download_url}")
            ota_dir = DATA_DIR / "ota"
            ota_dir.mkdir(parents=True, exist_ok=True)
            fw_file = ota_dir / "firmware_ota.bin"

            req = urllib.request.Request(download_url, headers={"User-Agent": "CoreIOT-LocalGateway/1.0"})
            with urllib.request.urlopen(req, timeout=45) as response, open(fw_file, "wb") as f:
                shutil.copyfileobj(response, f)

            downloaded_size = fw_file.stat().st_size
            print(f"[CoreIOT OTA] Step 2/4: Downloaded {downloaded_size} bytes to {fw_file}")

            expected_checksum = shared.get("fw_checksum")
            checksum_algo = str(shared.get("fw_checksum_algorithm") or "SHA256").strip().upper()
            if expected_checksum:
                if checksum_algo in ("SHA256", "SHA-256", "SHA_256"):
                    hasher = hashlib.sha256()
                elif checksum_algo == "MD5":
                    hasher = hashlib.md5()
                else:
                    raise RuntimeError(f"Unsupported OTA checksum algorithm: {checksum_algo}")
                with open(fw_file, "rb") as f_chk:
                    while chunk := f_chk.read(65536):
                        hasher.update(chunk)
                actual_checksum = hasher.hexdigest().lower()
                if actual_checksum != str(expected_checksum).strip().lower():
                    raise RuntimeError(
                        f"Checksum mismatch ({checksum_algo}): expected {expected_checksum}, got {actual_checksum}"
                    )
                print(f"[CoreIOT OTA] Checksum verified ({checksum_algo}): {actual_checksum}")

            self.mqtt_client.publish(TELEMETRY_TOPIC, json.dumps({"fw_state": "DOWNLOADED"}), qos=1)
            self.mqtt_client.publish(TELEMETRY_TOPIC, json.dumps({"fw_state": "VERIFIED"}), qos=1)
            self.buffer_repo.insert_event(
                category="OTA",
                severity="INFO",
                message=(
                    f"Checksum verified ({checksum_algo}) for {fw_title} v{fw_version} "
                    f"(current_fw={cur_fw}, wifi_status={wifi_state})"
                ),
                meta={
                    "fw_title": fw_title,
                    "fw_version": fw_version,
                    "current_fw": cur_fw,
                    "wifi_status": wifi_state,
                    "bytes": downloaded_size,
                },
            )

            print(
                f"[CoreIOT OTA] Step 3/4: Notifying CoreIOT: UPDATING. Flashing ESP32-S3... "
                f"(current_fw={cur_fw}, wifi_status={wifi_state})"
            )
            self.mqtt_client.publish(TELEMETRY_TOPIC, json.dumps({"fw_state": "UPDATING"}), qos=1)

            espota_tool = self._find_espota_script()
            target_ip = self.esp32_ip or os.getenv("ESP32_IP")
            if not target_ip:
                raise RuntimeError("ESP32-S3 is not connected / Wi-Fi IP unavailable for OTA.")
            if not espota_tool:
                raise RuntimeError("espota.py tool not found; cannot flash ESP32-S3.")

            print(f"[CoreIOT OTA] Pushing binary over Wi-Fi via ArduinoOTA to {target_ip}:3232...")
            cmd = [sys.executable, espota_tool, "-i", target_ip, "-p", "3232", "-f", str(fw_file)]
            proc = subprocess.run(cmd, capture_output=True, text=True, timeout=90)
            if proc.returncode != 0:
                err_detail = (proc.stderr or proc.stdout or "").strip()
                raise RuntimeError(f"ArduinoOTA flash failed (exit code {proc.returncode}): {err_detail}")
            print("[CoreIOT OTA] Wireless ArduinoOTA flash succeeded!")

            time.sleep(3)
            prev_fw = cur_fw
            self.current_fw_title = fw_title
            self.current_fw_version = fw_version
            with self.telemetry_lock:
                self.latest_telemetry["fw_version"] = self.current_fw_version

            print("\n=======================================================")
            print("[CoreIOT Web OTA] Step 4/4: Firmware update SUCCESS!")
            print(f"Previous FW: {prev_fw} -> Updated to: {self.current_fw_title} {self.current_fw_version}")
            print("=======================================================\n")
            self.mqtt_client.publish(
                TELEMETRY_TOPIC,
                json.dumps({
                    "current_fw_title": self.current_fw_title,
                    "current_fw_version": self.current_fw_version,
                    "fw_state": "UPDATED",
                }),
                qos=1,
            )
            self.buffer_repo.insert_event(
                category="OTA",
                severity="INFO",
                message=f"Firmware update SUCCESS: {prev_fw} -> {fw_title} v{fw_version} on {target_ip}",
                meta={
                    "prev_fw": prev_fw,
                    "fw_title": fw_title,
                    "fw_version": fw_version,
                    "ip": target_ip,
                },
            )

        except Exception as e:
            cur_fw, wifi_state = self._get_device_fw_and_wifi_status()
            err_msg = f"{e} | current_fw={cur_fw} | wifi_status={wifi_state}"
            print(f"[CoreIOT OTA Failure] {err_msg}")
            try:
                self.mqtt_client.publish(
                    TELEMETRY_TOPIC,
                    json.dumps({
                        "fw_state": "FAILED",
                        "fw_error": str(e),
                        "current_fw_version": cur_fw,
                        "wifi_status": wifi_state,
                    }),
                    qos=1,
                )
            except Exception:
                pass
            self.buffer_repo.insert_event(
                category="OTA",
                severity="ERROR",
                message=(
                    f"OTA failed for {fw_title} v{fw_version} "
                    f"(current_fw={cur_fw}, wifi_status={wifi_state}): {e}"
                ),
                meta={
                    "fw_title": fw_title,
                    "fw_version": fw_version,
                    "current_fw": cur_fw,
                    "wifi_status": wifi_state,
                },
            )
        finally:
            self.ota_updating = False
