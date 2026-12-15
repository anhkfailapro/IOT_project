"""Parse telemetry lines received from the ESP32-S3 node."""

import json
import math
import re
from typing import Any, Dict, Optional


def compute_dew_point_c(temp_c: float, hum_pct: float) -> float:
    """Magnus approximation for dew point temperature in Celsius."""
    h_clamped = max(1.0, min(100.0, hum_pct))
    a = 17.625
    b = 243.04
    gamma = (a * temp_c) / (b + temp_c) + math.log(h_clamped / 100.0)
    return round((b * gamma) / (a - gamma), 2)


def parse_uart_payload(line: Any) -> Optional[Dict[str, Any]]:
    """Parse UART telemetry lines supporting JSON and legacy text formats."""
    if not line:
        return None
    if isinstance(line, bytes):
        line = line.decode("utf-8", errors="ignore")
    elif not isinstance(line, str):
        return None
    cleaned = line.strip()
    if not cleaned:
        return None

    # 1. Standard JSON string from the firmware node
    if cleaned.startswith("{") and cleaned.endswith("}"):
        try:
            data = json.loads(cleaned)
            if not isinstance(data, dict):
                return None
            if any(isinstance(v, float) and not math.isfinite(v) for v in data.values()):
                return None

            if "temp" in data and "temperature" not in data:
                data["temperature"] = data["temp"]
            elif "temperature" in data and "temp" not in data:
                data["temp"] = data["temperature"]

            if "humi" in data and "humidity" not in data:
                data["humidity"] = data["humi"]
            elif "humidity" in data and "humi" not in data:
                data["humi"] = data["humidity"]

            if "risk" in data and "tinyml_risk" not in data:
                data["tinyml_risk"] = data["risk"]

            temp_val = float(data.get("temperature", 27.0) or 27.0)
            hum_val = float(data.get("humidity", 60.0) or 60.0)

            if "dew_point" not in data:
                data["dew_point"] = compute_dew_point_c(temp_val, hum_val)
            if "dew_spread" not in data:
                data["dew_spread"] = round(temp_val - float(data["dew_point"]), 2)
            if "fan_speed" not in data:
                data["fan_speed"] = 0
            if "alert" not in data:
                data["alert"] = 0

            return data
        except (json.JSONDecodeError, ValueError, TypeError):
            pass

    # 2. Legacy text log fallback
    m = re.search(
        r'Temp(?:erature)?:\s*([\d\.\-]+|nan|NAN).*?Hum(?:idity)?:\s*([\d\.\-]+|nan|NAN)%?(?:.*?Risk:\s*([\d\.\-]+))?(?:.*?Fan:\s*(\d+)%?)?',
        cleaned,
        re.IGNORECASE,
    )
    if m:
        try:
            temp_val = float(m.group(1))
            if not math.isfinite(temp_val):
                temp_val = 27.0
        except ValueError:
            temp_val = 27.0
        try:
            hum_val = float(m.group(2))
            if not math.isfinite(hum_val):
                hum_val = 60.0
        except ValueError:
            hum_val = 60.0

        dew_pt = compute_dew_point_c(temp_val, hum_val)
        dew_sp = round(temp_val - dew_pt, 2)
        payload: Dict[str, Any] = {
            "temp": temp_val,
            "temperature": temp_val,
            "humi": hum_val,
            "humidity": hum_val,
            "dew_point": dew_pt,
            "dew_spread": dew_sp,
            "fan_speed": int(m.group(4)) if m.group(4) else 0,
            "alert": 0,
        }
        if m.group(3):
            try:
                payload["tinyml_risk"] = float(m.group(3))
            except ValueError:
                pass
        return payload

    return None
