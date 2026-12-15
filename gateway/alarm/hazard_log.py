"""Sensor alarm state (with hysteresis) and the microclimate hazard event log."""

import time
from typing import Any, Dict

from ..config import (
    DEW_SPREAD_CLEAR_C,
    DEW_SPREAD_DANGER_C,
    HUMIDITY_CLEAR_THRESHOLD,
    LOG_DIR,
    TEMP_CLEAR_THRESHOLD_C,
)


class AlarmMixin:
    """Alarm state + hazard log (used by LocalHardwareGateway)."""

    def sensor_alarm_active(self) -> bool:
        with self.telemetry_lock:
            return self.local_alarm_active

    def update_sensor_alarm_state(self, payload: Dict[str, Any]):
        temperature = float(payload.get("temperature", payload.get("temp", 27.0)) or 27.0)
        humidity = float(payload.get("humidity", payload.get("humi", 60.0)) or 60.0)
        dew_spread = float(payload.get("dew_spread", 6.0) or 6.0)
        alert_flag = int(payload.get("alert", 0) or 0)
        with self.telemetry_lock:
            t_alarm = self.temp_threshold
            t_clear = min(TEMP_CLEAR_THRESHOLD_C, t_alarm - 1.0)
            h_alarm = self.humidity_threshold
            h_clear = min(HUMIDITY_CLEAR_THRESHOLD, h_alarm - 5.0)

            previous = self.local_alarm_active
            if not self._hazard_alarm_active and (
                temperature >= t_alarm
                or humidity >= h_alarm
                or dew_spread <= DEW_SPREAD_DANGER_C
                or alert_flag == 1
            ):
                self._hazard_alarm_active = True
            elif self._hazard_alarm_active and (
                temperature <= t_clear
                and humidity <= h_clear
                and dew_spread >= DEW_SPREAD_CLEAR_C
                and alert_flag == 0
            ):
                self._hazard_alarm_active = False
            self.local_alarm_active = self._hazard_alarm_active
            return self.local_alarm_active, self.local_alarm_active != previous

    def dispatch_hazard_log(self, payload: Dict[str, Any], force: bool = False) -> None:
        """Record microclimate/condensation hazard event to gateway log."""
        now_ts = time.time()
        if not force and (now_ts - self.last_alert_dispatch_ts < 20.0):
            return
        self.last_alert_dispatch_ts = now_ts

        t_val = float(payload.get("temperature", payload.get("temp", 0.0)) or 0.0)
        h_val = float(payload.get("humidity", payload.get("humi", 0.0)) or 0.0)
        dp_val = float(payload.get("dew_point", 0.0) or 0.0)
        sp_val = float(payload.get("dew_spread", 0.0) or 0.0)
        fan_val = int(payload.get("fan_speed", 0) or 0)
        risk_val = float(payload.get("tinyml_risk", 0.0) or 0.0)
        fw_val = str(payload.get("fw_version") or self.current_fw_version or "1.0.1")
        ts_str = time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(now_ts))

        record = (
            "======================================================================\n"
            "MICROCLIMATE & CONDENSATION HAZARD EVENT LOG\n"
            "======================================================================\n"
            f"Timestamp  : {ts_str}\n"
            f"Firmware   : {fw_val}\n"
            f"Temperature: {t_val:.2f} C\n"
            f"Humidity   : {h_val:.2f} %RH\n"
            f"Dew Point  : {dp_val:.2f} C\n"
            f"Dew Spread : {sp_val:.2f} C\n"
            f"Fan Speed  : {fan_val}%\n"
            f"TinyML Risk: {risk_val:.3f}\n"
            "======================================================================\n"
        )

        print(
            f"\n[Microclimate Hazard] FW={fw_val}, T={t_val:.1f}C, H={h_val:.1f}%, "
            f"Spread={sp_val:.1f}C, Fan={fan_val}%, Risk={risk_val:.3f}"
        )
        try:
            log_dir = LOG_DIR
            log_dir.mkdir(parents=True, exist_ok=True)
            log_file = log_dir / "microclimate_hazard_log.txt"
            with open(log_file, "a", encoding="utf-8") as f:
                f.write(record + "\n")
        except Exception as err:
            print(f"[Hazard Log Warning] {err}")
