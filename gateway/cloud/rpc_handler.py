"""RPC methods from CoreIOT: fan speed and alarm thresholds."""

import re
from typing import Any, Dict, Optional


class RpcMixin:
    """RPC request handling (used by LocalHardwareGateway)."""

    def rpc_state(self, method: str):
        if method in ("getFanSpeed", "getFan"):
            with self.telemetry_lock:
                return int(self.latest_telemetry.get("fan_speed", 0))
        if method in ("getTempThreshold", "getTemp"):
            with self.telemetry_lock:
                return float(self.temp_threshold)
        if method in ("getHumidityThreshold", "getHumiThreshold", "getHumi"):
            with self.telemetry_lock:
                return float(self.humidity_threshold)
        if method == "getState":
            with self.telemetry_lock:
                if self.active_threshold_target == "humidity":
                    return float(self.humidity_threshold)
                return float(self.temp_threshold)
        return None

    def _extract_number(self, params: Any) -> Optional[float]:
        if isinstance(params, (int, float)) and not isinstance(params, bool):
            return float(params)
        if isinstance(params, dict):
            for k in ("value", "temp_threshold", "humidity_threshold", "threshold", "delta", "step"):
                if k in params and params[k] is not None:
                    num = self._extract_number(params[k])
                    if num is not None:
                        return num
            return None
        if isinstance(params, str):
            s = params.strip()
            try:
                return float(s)
            except ValueError:
                m = re.search(r"[-+]?\d+(?:\.\d+)?", s)
                if m:
                    return float(m.group(0))
        return None

    def rpc_command(self, method: str, params) -> Dict[str, Any]:
        if method in ("setFanSpeed", "fan_speed", "manualSetFanSpeed", "fan"):
            val_num = self._extract_number(params)
            if val_num is None:
                return {}
            val = max(-1, min(100, int(val_num)))
            return {"fan_speed": val}

        if method in ("setTempThreshold", "setTemp", "setState"):
            num = self._extract_number(params)
            if num is None:
                return {}
            with self.telemetry_lock:
                if method == "setState" and self.active_threshold_target == "humidity":
                    new_h = self.humidity_threshold + num if abs(num) <= 5.0 and num != self.humidity_threshold else num
                    self.humidity_threshold = round(max(10.0, min(100.0, float(new_h))), 2)
                else:
                    self.active_threshold_target = "temp"
                    new_t = self.temp_threshold + num if abs(num) <= 5.0 and num != self.temp_threshold else num
                    self.temp_threshold = round(max(5.0, min(80.0, float(new_t))), 2)
            self._publish_thresholds_to_cloud()
            print(
                f"[Threshold Updated] temp_threshold={self.temp_threshold}, "
                f"humidity_threshold={self.humidity_threshold}"
            )
            return {"temp_threshold": self.temp_threshold}

        if method in ("setHumidityThreshold", "setHumiThreshold", "setHumi"):
            num = self._extract_number(params)
            if num is None:
                return {}
            with self.telemetry_lock:
                self.active_threshold_target = "humidity"
                new_h = self.humidity_threshold + num if abs(num) <= 5.0 and num != self.humidity_threshold else num
                self.humidity_threshold = round(max(10.0, min(100.0, float(new_h))), 2)
            self._publish_thresholds_to_cloud()
            print(
                f"[Threshold Updated] temp_threshold={self.temp_threshold}, "
                f"humidity_threshold={self.humidity_threshold}"
            )
            return {"humidity_threshold": self.humidity_threshold}

        return {}
