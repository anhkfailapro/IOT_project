"""
Gateway configuration: broker, MQTT topics, thresholds, runtime paths.

Secrets are never stored in code. COREIOT_TOKEN (and optional ESP32_IP,
OTA_DELAY_SEC, ESPOTA_PATH) are read from the environment or from gateway/.env
(see .env.example). Command-line options override them.
"""

import os
import sys
from pathlib import Path

GATEWAY_DIR = Path(__file__).resolve().parent
PROJECT_ROOT = GATEWAY_DIR.parent
DATA_DIR = GATEWAY_DIR / "data"          # SQLite buffer + downloaded OTA image (git-ignored)
LOG_DIR = GATEWAY_DIR / "logs"           # hazard event log (git-ignored)
ENV_FILE = GATEWAY_DIR / ".env"


def load_env_file(path: Path = ENV_FILE) -> None:
    """Load KEY=VALUE lines from a .env file into os.environ (existing values win)."""
    if not path.is_file():
        return
    for raw in path.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        os.environ.setdefault(key.strip(), value.strip().strip('"').strip("'"))


load_env_file()

# UART defaults
DEFAULT_BAUDRATE = 115200
DEFAULT_PORT = "COM3" if sys.platform == "win32" else "/dev/ttyUSB0"
WEB_PORT = 5050
DEFAULT_OTA_DELAY_SEC = float(os.getenv("OTA_DELAY_SEC", "60"))

# CoreIOT Cloud Broker configuration
BROKER_ADDRESS = "app.coreiot.io"
BROKER_PORT = 1883
ACCESS_TOKEN = os.getenv("COREIOT_TOKEN", "")
DEFAULT_DEVICE_NAME = "Microclimate_Gateway"

# Topics (Supports both ThingsBoard Gateway API and Device API)
TELEMETRY_TOPIC = "v1/devices/me/telemetry"
RPC_REQUEST_TOPIC = "v1/devices/me/rpc/request/+"
GATEWAY_TELEMETRY_TOPIC = "v1/gateway/telemetry"
GATEWAY_RPC_TOPIC = "v1/gateway/rpc"

# Microclimate & condensation thresholds aligned with firmware/detector
TEMP_ALARM_THRESHOLD_C = 33.0
TEMP_CLEAR_THRESHOLD_C = 32.0
HUMIDITY_ALARM_THRESHOLD = 85.0
HUMIDITY_CLEAR_THRESHOLD = 80.0
DEW_SPREAD_DANGER_C = 2.5
DEW_SPREAD_CLEAR_C = 3.5
