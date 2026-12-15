"""
Local IoT Gateway entry point (ESP32-S3 microclimate node over USB UART).

Run from the repository root:
    python -m gateway --port COM5 --gateway-api
The CoreIOT token comes from --token, the COREIOT_TOKEN environment variable or gateway/.env.
"""

import argparse

from .config import (
    ACCESS_TOKEN,
    BROKER_ADDRESS,
    DEFAULT_BAUDRATE,
    DEFAULT_DEVICE_NAME,
    DEFAULT_OTA_DELAY_SEC,
    WEB_PORT,
)
from .core.gateway import LocalHardwareGateway


def main():
    parser = argparse.ArgumentParser(description="HCMUT Local Hardware IoT Gateway (ESP32-S3 Microclimate)")
    parser.add_argument("--port", "-p", default=None, help="Serial COM port (e.g., COM3 or /dev/ttyUSB0)")
    parser.add_argument("--baud", "-b", type=int, default=DEFAULT_BAUDRATE, help="Baudrate (default: 115200)")
    parser.add_argument("--web-port", "-w", type=int, default=WEB_PORT, help="Web Monitor UI port (default: 5050)")
    parser.add_argument("--broker", default=BROKER_ADDRESS, help="MQTT Broker host")
    parser.add_argument("--token", default=ACCESS_TOKEN, help="CoreIOT device access token (default: COREIOT_TOKEN from env or gateway/.env)")
    parser.add_argument("--device-name", default=DEFAULT_DEVICE_NAME, help="Device/Gateway name in CoreIOT")
    parser.add_argument("--esp32-ip", default=None, help="ESP32-S3 Wi-Fi IP address for OTA")
    parser.add_argument("--ota-delay", type=float, default=DEFAULT_OTA_DELAY_SEC, help="Seconds to wait before running OTA after assignment (default: 60)")
    parser.add_argument("--device-api", action="store_true", help="Use Device API (v1/devices/me/telemetry)")
    parser.add_argument("--gateway-api", action="store_true", help="Send telemetry for child device using Gateway API")
    args = parser.parse_args()
    if not args.token:
        parser.error("CoreIOT token missing: pass --token or set COREIOT_TOKEN in gateway/.env")

    gw = LocalHardwareGateway(
        serial_port=args.port,
        baudrate=args.baud,
        web_port=args.web_port,
        broker=args.broker,
        token=args.token,
        device_name=args.device_name,
        use_gateway_api=args.gateway_api and not args.device_api,
        esp32_ip=args.esp32_ip,
        ota_delay_sec=args.ota_delay,
    )
    gw.run()


if __name__ == "__main__":
    main()
