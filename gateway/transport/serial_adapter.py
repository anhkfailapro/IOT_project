"""USB UART connection to the YoloUNO ESP32-S3 (auto port detection, reconnect)."""

import json
import threading
from typing import Optional

import serial
import serial.tools.list_ports

from ..config import DEFAULT_BAUDRATE, DEFAULT_PORT


class HardwareSerialAdapter:
    """Manages UART serial connectivity to the physical YoloUNO ESP32-S3 board."""

    def __init__(self, port_name: Optional[str] = None, baudrate: int = DEFAULT_BAUDRATE):
        self.port_name = port_name
        self.baudrate = baudrate
        self.ser: Optional[serial.Serial] = None
        self.lock = threading.Lock()

    def auto_detect_port(self) -> str:
        """Scan available serial ports for ESP32/CH340/CP210x USB bridge descriptors."""
        ports = list(serial.tools.list_ports.comports())
        for p in ports:
            desc = (p.description or "").upper()
            hwid = (p.hwid or "").upper()
            if any(k in desc or k in hwid for k in ["ESP32", "CH340", "CP210", "UART", "USB SERIAL", "303A"]):
                print(f"[UART Auto-detect] Identified IoT board at {p.device} ({p.description})")
                return p.device
        if ports:
            print(f"[UART Auto-detect] No specific signature matched. Defaulting to first port: {ports[0].device}")
            return ports[0].device
        return DEFAULT_PORT

    def open(self) -> bool:
        """Open the serial port connection."""
        target_port = self.port_name or self.auto_detect_port()
        with self.lock:
            try:
                self.ser = serial.Serial(target_port, self.baudrate, timeout=1.0)
                try:
                    self.ser.dtr = True
                    self.ser.rts = True
                except Exception:
                    pass
                self.ser.reset_input_buffer()
                print(f"[UART Serial] Opened port {target_port} at {self.baudrate} baud.")
                return True
            except Exception as e:
                print(f"[UART Serial] Port {target_port} currently unavailable: {e}")
                self.ser = None
                return False

    def read_line(self) -> Optional[str]:
        """Read a single line from the serial connection."""
        with self.lock:
            if not self.ser or not self.ser.is_open:
                return None
            try:
                line = self.ser.readline().decode("utf-8", errors="ignore").strip()
                return line if line else None
            except Exception as e:
                print(f"[UART Read Error] {e}")
                self.close()
                return None

    def write_command(self, cmd: dict) -> bool:
        """Serialize and transmit a JSON command payload down to ESP32-S3 over UART."""
        with self.lock:
            if not self.ser or not self.ser.is_open:
                print("[UART Write Error] Serial port is not open. Command dropped.")
                return False
            try:
                msg = json.dumps(cmd) + "\n"
                self.ser.write(msg.encode("utf-8"))
                self.ser.flush()
                print(f"[UART Serial TX -> ESP32-S3] {msg.strip()}")
                return True
            except Exception as e:
                print(f"[UART Write Error] Serial transmit failure: {e}")
                return False

    def close(self):
        with self.lock:
            if self.ser and self.ser.is_open:
                try:
                    self.ser.close()
                except Exception:
                    pass
            self.ser = None
