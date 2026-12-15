#!/usr/bin/env python3
"""
upload_ota_firmware.py
======================
Automated OTA Firmware Upload and Assignment Tool for CoreIOT / ThingsBoard.
Complies with HCMUT IoT Course Criterion T14 (Firmware OTA Update).
"""

import argparse
import hashlib
import logging
import os
import sys
from pathlib import Path

import requests

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(message)s"
)
logger = logging.getLogger("TB_OTA_Uploader")

DEFAULT_HOST = os.getenv("TB_REST_HOST", "https://app.coreiot.io").rstrip("/")
DEFAULT_USER = os.getenv("TB_REST_USER", "").strip()
DEFAULT_PASS = os.getenv("TB_REST_PASS", "").strip()
DEFAULT_DEVICE_NAME = os.getenv("TB_DEVICE_NAME", "BTL_IOT")
DEFAULT_TITLE = os.getenv("TB_OTA_TITLE", "yolo_firmware")
DEFAULT_VERSION = os.getenv("TB_OTA_VERSION", "1.0.2")
DEFAULT_CURRENT_FW = os.getenv("ESP32_CURRENT_FW", "v1.0.1")
DEFAULT_WIFI_STATUS = os.getenv("ESP32_WIFI_STATUS", "DISCONNECTED / NO_IP")

PROJECT_ROOT = Path(__file__).resolve().parent.parent.parent
DEFAULT_BIN_PATH = PROJECT_ROOT / "firmware" / "releases" / "firmware_v1.0.2.bin"


def compute_sha256(filepath: Path) -> str:
    """Compute SHA256 hex digest of a binary file."""
    h = hashlib.sha256()
    with open(filepath, "rb") as f:
        while chunk := f.read(65536):
            h.update(chunk)
    return h.hexdigest()


def authenticate(host: str, username: str, password: str) -> str:
    """Authenticate with CoreIOT / ThingsBoard REST API and return Bearer token."""
    login_url = f"{host}/api/auth/login"
    logger.info("Authenticating with REST API at %s as %s...", host, username)
    res = requests.post(login_url, json={"username": username, "password": password}, timeout=20)
    if res.status_code != 200:
        logger.error("Authentication failed (HTTP %d): %s", res.status_code, res.text)
        sys.exit(1)
    token = res.json().get("token")
    if not token:
        logger.error("Authentication response missing token: %s", res.text)
        sys.exit(1)
    return token


def get_device_info(host: str, token: str, device_name: str) -> dict:
    """Retrieve device entity and deviceProfileId by exact device name."""
    headers = {"X-Authorization": f"Bearer {token}"}
    url = f"{host}/api/tenant/devices"
    res = requests.get(url, headers=headers, params={"deviceName": device_name}, timeout=20)
    if res.status_code != 200:
        logger.error("Failed to find device '%s' (HTTP %d): %s", device_name, res.status_code, res.text)
        sys.exit(1)
    dev = res.json()
    if not isinstance(dev, dict) or "id" not in dev or "id" not in dev["id"]:
        logger.error("Unexpected device payload for '%s': %s", device_name, dev)
        sys.exit(1)
    logger.info(
        "Located device '%s' (ID: %s, Profile ID: %s)",
        device_name,
        dev["id"]["id"],
        (dev.get("deviceProfileId") or {}).get("id"),
    )
    return dev


def create_ota_package(host: str, token: str, title: str, version: str, profile_id: dict, device: dict) -> str:
    """Delete an existing package with matching title+version if possible, then create a fresh OTA package."""
    headers = {"X-Authorization": f"Bearer {token}"}

    list_url = f"{host}/api/otaPackages"
    res = requests.get(
        list_url,
        headers=headers,
        params={"pageSize": 50, "page": 0, "sortProperty": "createdTime", "sortOrder": "DESC"},
        timeout=20,
    )
    if res.status_code == 200:
        for pkg in res.json().get("data", []):
            if pkg.get("title") == title and pkg.get("version") == version:
                pkg_id = pkg["id"]["id"]
                logger.info("Found existing OTA package '%s' v%s (ID: %s).", title, version, pkg_id)
                if (device.get("firmwareId") or {}).get("id") == pkg_id:
                    logger.info("Unassigning firmware from '%s' before deleting old package...", device.get("name"))
                    dev_unassign = dict(device)
                    dev_unassign["firmwareId"] = None
                    un_res = requests.post(f"{host}/api/device", headers=headers, json=dev_unassign, timeout=20)
                    if un_res.status_code != 200:
                        logger.error("Failed to unassign firmware before delete (HTTP %d): %s", un_res.status_code, un_res.text)
                        sys.exit(1)
                del_res = requests.delete(f"{host}/api/otaPackage/{pkg_id}", headers=headers, timeout=20)
                if del_res.status_code in (200, 204):
                    logger.info("Deleted old package '%s' v%s cleanly.", title, version)
                else:
                    logger.error(
                        "Cannot delete existing OTA package '%s' v%s (HTTP %d): %s. Use a new --version.",
                        title,
                        version,
                        del_res.status_code,
                        del_res.text,
                    )
                    sys.exit(1)
                break

    create_url = f"{host}/api/otaPackage"
    payload = {
        "type": "FIRMWARE",
        "title": title,
        "version": version,
        "deviceProfileId": profile_id,
    }
    logger.info("Creating OTA Package: title='%s', version='%s'...", title, version)
    res = requests.post(create_url, headers=headers, json=payload, timeout=20)
    if res.status_code != 200:
        logger.error("Failed to create OTA package (HTTP %d): %s", res.status_code, res.text)
        sys.exit(1)
    pkg_id = res.json()["id"]["id"]
    logger.info("Created OTA Package successfully (ID: %s)", pkg_id)
    return pkg_id


def upload_firmware_binary(host: str, token: str, pkg_id: str, bin_file: Path) -> dict:
    """Upload firmware binary stream with SHA256 checksum to the OTA Package."""
    headers = {"X-Authorization": f"Bearer {token}"}
    url = f"{host}/api/otaPackage/{pkg_id}"
    file_size = bin_file.stat().st_size
    sha256_hash = compute_sha256(bin_file)
    logger.info("Uploading '%s' (%d bytes, SHA256: %s)...", bin_file.name, file_size, sha256_hash)

    with open(bin_file, "rb") as f:
        files = {"file": (bin_file.name, f, "application/octet-stream")}
        params = {"checksumAlgorithm": "SHA256"}
        res = requests.post(url, headers=headers, params=params, files=files, timeout=120)

    if res.status_code != 200:
        logger.error("Failed to upload binary (HTTP %d): %s", res.status_code, res.text)
        sys.exit(1)

    data = res.json()
    logger.info("Binary upload complete: hasData=%s, Checksum=%s", data.get("hasData"), data.get("checksum"))
    return data


def assign_firmware_to_device(
    host: str,
    token: str,
    device: dict,
    pkg_id: str,
    current_fw: str,
    wifi_status: str,
) -> None:
    """Assign OTA Package to the device entity and log current FW & Wi-Fi state."""
    headers = {"X-Authorization": f"Bearer {token}"}
    updated_device = dict(device)
    updated_device["firmwareId"] = {"entityType": "OTA_PACKAGE", "id": pkg_id}
    url = f"{host}/api/device"
    logger.info(
        "Assigning firmware package to device '%s' (current_fw=%s, wifi_status=%s)...",
        updated_device["name"],
        current_fw,
        wifi_status,
    )
    res = requests.post(url, headers=headers, json=updated_device, timeout=20)
    if res.status_code != 200:
        logger.error(
            "Failed to assign firmware to device '%s' (current_fw=%s, wifi_status=%s, HTTP %d): %s",
            updated_device["name"],
            current_fw,
            wifi_status,
            res.status_code,
            res.text,
        )
        sys.exit(1)
    logger.info(
        "Firmware package assigned to device '%s' (current_fw=%s, wifi_status=%s)",
        updated_device["name"],
        current_fw,
        wifi_status,
    )


def main() -> None:
    parser = argparse.ArgumentParser(description="Upload and assign OTA Firmware to CoreIOT / ThingsBoard")
    parser.add_argument("--host", default=DEFAULT_HOST, help="CoreIOT / ThingsBoard REST host")
    parser.add_argument("--user", default=DEFAULT_USER, help="REST username (or set TB_REST_USER)")
    parser.add_argument("--password", default=DEFAULT_PASS, help="REST password (or set TB_REST_PASS)")
    parser.add_argument("--device", default=DEFAULT_DEVICE_NAME, help="Target device name")
    parser.add_argument("--title", default=DEFAULT_TITLE, help="Firmware package title")
    parser.add_argument("--version", default=DEFAULT_VERSION, help="Firmware version")
    parser.add_argument("--current-fw", default=DEFAULT_CURRENT_FW, help="Current firmware version on ESP32-S3")
    parser.add_argument("--wifi-status", default=DEFAULT_WIFI_STATUS, help="Current Wi-Fi status of ESP32-S3")
    parser.add_argument("--file", default=str(DEFAULT_BIN_PATH), help="Path to firmware .bin file")

    args = parser.parse_args()
    if not args.user or not args.password:
        logger.error("Missing credentials. Pass --user/--password or set TB_REST_USER and TB_REST_PASS.")
        sys.exit(1)

    bin_path = Path(args.file)
    if not bin_path.exists():
        logger.error("Firmware file not found at: %s", bin_path)
        sys.exit(1)

    print("=" * 65)
    print("   CoreIOT / ThingsBoard OTA Firmware Provisioner")
    print(f" -> Host       : {args.host}")
    print(f" -> Device     : {args.device}")
    print(f" -> Current FW : {args.current_fw}")
    print(f" -> Wi-Fi State: {args.wifi_status}")
    print(f" -> Target FW  : {args.title} v{args.version}")
    print(f" -> File       : {bin_path} ({bin_path.stat().st_size} bytes)")
    print("=" * 65)

    jwt_token = authenticate(args.host, args.user, args.password)
    device = get_device_info(args.host, jwt_token, args.device)
    profile_id = device.get("deviceProfileId")
    pkg_id = create_ota_package(args.host, jwt_token, args.title, args.version, profile_id, device)
    upload_firmware_binary(args.host, jwt_token, pkg_id, bin_path)

    latest_device = get_device_info(args.host, jwt_token, args.device)
    assign_firmware_to_device(args.host, jwt_token, latest_device, pkg_id, args.current_fw, args.wifi_status)

    print("\n" + "=" * 65)
    print("OTA Firmware Package Deployed Successfully!")
    print(f"Current FW     : {args.current_fw} | Wi-Fi Status: {args.wifi_status}")
    print(f"OTA Updates UI : {args.host}/#/otaUpdates")
    print(f"Device Details : {args.host}/#/devices/{latest_device['id']['id']}")
    print("CoreIOT will push OTA shared attributes over MQTT to the target device.")
    print("=" * 65 + "\n")


if __name__ == "__main__":
    main()