"""
BACKUP COPY of 02_Local_Gateway/hardware_gateway/LocalGateway.py (2026-12-07).

This module is NOT imported by anything. The active LocalGateway.py still contains
all of this code, unchanged. Later, when a feature is removed from LocalGateway.py,
copy the block back from here to the place named in its comment.
Lines inside existing functions are kept as comments (# |) so this file stays valid Python.
"""

# =====================================================================
# [B-04] BLE transport - not a registered technology code
# =====================================================================

# --- module constants, after the imports ---
# BLE GATT configuration matching 01_Firmware_EndNode
BLE_DEFAULT_DEVICE_NAME = "YoloUNO_Microclimate"
BLE_SERVICE_UUID = "4fafc201-1fb5-459e-8fcc-c5c9c331914b"
BLE_CHAR_TELEMETRY_UUID = "beb5483e-36e1-4688-b7f5-ea07361b26a8"
BLE_CHAR_COMMAND_UUID = "1c95d5e3-d8f7-413a-bf3d-7a2e5d7be87e"


# --- class, before class LocalHardwareGateway ---
class BLEGatewayAdapter:
    """Manages BLE wireless connectivity to ESP32-S3 YoloUNO using Bleak."""

    def __init__(self, target_name: str = BLE_DEFAULT_DEVICE_NAME, target_mac: Optional[str] = None):
        self.target_name = target_name
        self.target_mac = target_mac
        self.rx_queue: queue.Queue = queue.Queue(maxsize=200)
        self.tx_queue: queue.Queue = queue.Queue()
        self.loop: Optional[asyncio.AbstractEventLoop] = None
        self.thread: Optional[threading.Thread] = None
        self.running = False
        self.connected = False
        self.lock = threading.Lock()

    def start(self):
        if self.running:
            return
        self.running = True
        self.thread = threading.Thread(target=self._run_loop, daemon=True, name="BLEAdapterWorker")
        self.thread.start()

    def _run_loop(self):
        self.loop = asyncio.new_event_loop()
        asyncio.set_event_loop(self.loop)
        try:
            self.loop.run_until_complete(self._ble_worker())
        except Exception as e:
            print(f"[BLE Worker Exception] {e}")
        finally:
            if self.loop and not self.loop.is_closed():
                self.loop.close()

    async def _ble_worker(self):
        from bleak import BleakClient, BleakScanner

        print(f"[BLE Adapter] Wireless BLE worker initialized. Target: '{self.target_name}'")
        while self.running:
            try:
                device = None
                if self.target_mac:
                    print(f"[BLE Scanner] Scanning for device address {self.target_mac}...")
                    device = await BleakScanner.find_device_by_address(self.target_mac, timeout=6.0)
                else:
                    print(f"[BLE Scanner] Scanning for BLE device named '{self.target_name}'...")
                    device = await BleakScanner.find_device_by_filter(
                        lambda d, ad: (d.name and self.target_name.lower() in d.name.lower())
                        or (ad.local_name and self.target_name.lower() in ad.local_name.lower())
                        or (BLE_SERVICE_UUID.lower() in [u.lower() for u in (ad.service_uuids or [])]),
                        timeout=5.0,
                    )

                if not device:
                    print(f"[BLE Scanner] Device '{self.target_name}' not found. Retrying in 3.0s...")
                    await asyncio.sleep(3.0)
                    continue

                dev_title = device.name or getattr(device, "address", "ESP32-S3")
                print(f"[BLE Adapter] Discovered '{dev_title}' [{device.address}]. Establishing connection...")

                disconnected_event = asyncio.Event()

                def _on_disconnect(client):
                    print(f"\n[BLE Adapter] Connection lost with {dev_title}. Will attempt automatic reconnect...")
                    with self.lock:
                        self.connected = False
                    disconnected_event.set()

                async with BleakClient(device, disconnected_callback=_on_disconnect, timeout=10.0) as client:
                    with self.lock:
                        self.connected = True
                    print(f"[BLE Adapter] SUCCESS: Connected to {dev_title} [{device.address}]")

                    def _notification_callback(sender, data: bytearray):
                        text = data.decode("utf-8", errors="ignore").strip()
                        if text:
                            try:
                                self.rx_queue.put_nowait(text)
                            except queue.Full:
                                try:
                                    self.rx_queue.get_nowait()
                                    self.rx_queue.put_nowait(text)
                                except Exception:
                                    pass

                    await client.start_notify(BLE_CHAR_TELEMETRY_UUID, _notification_callback)
                    print(f"[BLE Adapter] Subscribed to Telemetry (UUID: {BLE_CHAR_TELEMETRY_UUID}). Streaming active.")

                    while self.running and client.is_connected and not disconnected_event.is_set():
                        while not self.tx_queue.empty():
                            try:
                                cmd_str = self.tx_queue.get_nowait()
                                await client.write_gatt_char(BLE_CHAR_COMMAND_UUID, cmd_str.encode("utf-8"), response=False)
                                print(f"[BLE Adapter TX -> ESP32-S3] {cmd_str.strip()}")
                                self.tx_queue.task_done()
                            except Exception as tx_err:
                                print(f"[BLE Adapter TX Error] Command write failed: {tx_err}")

                        await asyncio.sleep(0.05)

                    with self.lock:
                        self.connected = False

                    try:
                        await client.stop_notify(BLE_CHAR_TELEMETRY_UUID)
                    except Exception:
                        pass

            except Exception as e:
                print(f"[BLE Adapter Exception] {e}")
                with self.lock:
                    self.connected = False
                await asyncio.sleep(3.0)

    def open(self) -> bool:
        if not self.running:
            self.start()
        return True

    def read_line(self, timeout: float = 0.5) -> Optional[str]:
        try:
            return self.rx_queue.get(timeout=timeout)
        except queue.Empty:
            return None

    def write_command(self, cmd: dict) -> bool:
        if not self.is_connected():
            print("[BLE Write Error] BLE client not connected. Command dropped.")
            return False
        try:
            msg = json.dumps(cmd) + "\n"
            self.tx_queue.put(msg)
            return True
        except Exception as e:
            print(f"[BLE Write Error] {e}")
            return False

    def is_connected(self) -> bool:
        with self.lock:
            return self.connected

    def close(self):
        self.running = False
        with self.lock:
            self.connected = False


# --- LocalHardwareGateway.__init__(): transport selection ---
# |         # 2. Transport Adapter (BLE or UART)
# |         self.transport = transport.lower()
# |         if self.transport == "ble":
# |             self.adapter = BLEGatewayAdapter(target_name=ble_name, target_mac=ble_mac)
# |         else:
# |             self.adapter = HardwareSerialAdapter(serial_port, baudrate)
# |         self.serial_adapter = self.adapter

# --- LocalHardwareGateway.__init__(): label ---
# |         gw_label = f"Wireless BLE ({ble_name})" if self.transport == "ble" else "Hardware (UART ESP32-S3)"

# --- LocalHardwareGateway.run(): BLE line ---
# |         if self.transport == "ble":
# |             print(f" -> Transport Mode       : Wireless BLE (Target: {getattr(self.adapter, 'target_name', BLE_DEFAULT_DEVICE_NAME)})")
# |         else:
# |             print(f" -> Serial Configuration : {getattr(self.adapter, 'port_name', None) or 'Auto-detect'} @ {getattr(self.adapter, 'baudrate', DEFAULT_BAUDRATE)}")

# --- main(): BLE command-line options ---
# |     parser.add_argument("--transport", "-t", choices=["serial", "ble"], default="serial", help="Transport mode: serial (UART) or ble (Bluetooth Low Energy)")
# |     parser.add_argument("--ble", action="store_true", help="Shortcut to run with wireless BLE transport")
# |     parser.add_argument("--ble-name", default=BLE_DEFAULT_DEVICE_NAME, help="BLE advertising device name")
# |     parser.add_argument("--ble-mac", default=None, help="Target BLE MAC address (optional)")
# |     transport_mode = "ble" if args.ble else args.transport
# |         transport=transport_mode,
# |         ble_name=args.ble_name,
# |         ble_mac=args.ble_mac,


# =====================================================================
# [B-05] CoreIOT OTA - T14 not complete
# =====================================================================

# --- LocalHardwareGateway.__init__(): OTA state (section 6) ---
# |         self.current_fw_title = "yolo_uno_v101"
# |         self.current_fw_version = "1.0.1"
# |         self.esp32_ip: Optional[str] = esp32_ip
# |         self.ota_updating = False

# --- LocalHardwareGateway.on_mqtt_connect(): attribute request + fw_state report ---
# NOTE: the same request also fetches temp_threshold / humidity_threshold. Keep those.
# |             client.subscribe("v1/devices/me/attributes")
# |             client.subscribe("v1/devices/me/attributes/response/+")
# |             client.publish(
# |                 "v1/devices/me/attributes/request/1",
# |                 json.dumps({
# |                     "sharedKeys": "fw_title,fw_version,fw_checksum,fw_checksum_algorithm,fw_size,fw_tag,temp_threshold,humidity_threshold"
# |                 }),
# |             )
# |             client.publish(
# |                 TELEMETRY_TOPIC,
# |                 json.dumps({
# |                     "current_fw_title": self.current_fw_title,
# |                     "current_fw_version": self.current_fw_version,
# |                     "fw_state": "UPDATED",
# |                     "temp_threshold": self.temp_threshold,
# |                     "humidity_threshold": self.humidity_threshold,
# |                 }),
# |             )
# |             print(
# |                 f"[CoreIOT Cloud] Initialized OTA & Threshold state "
# |                 f"(TempTh={self.temp_threshold}, HumiTh={self.humidity_threshold})"
# |             )

# --- LocalHardwareGateway.on_mqtt_message(): end of the shared-attributes branch ---
# |                     self.handle_ota_attributes(shared)

# --- main(): OTA option ---
# |     parser.add_argument("--esp32-ip", default=None, help="ESP32-S3 Wi-Fi IP address for OTA")
# |         esp32_ip=args.esp32_ip,


class LocalHardwareGateway:  # partial copy: only the OTA methods
    # --- CoreIOT Web OTA Handlers ---
    def handle_ota_attributes(self, shared: Dict[str, Any]):
        """Detect and handle firmware packages assigned from Web CoreIOT/ThingsBoard."""
        fw_title = shared.get("fw_title")
        fw_version = shared.get("fw_version")
        if not fw_title or not fw_version:
            return
        if fw_version == self.current_fw_version:
            return
        if self.ota_updating:
            print(f"[CoreIOT OTA] Update already running. Skipping {fw_title} {fw_version}.")
            return

        print(f"\n=======================================================")
        print(f"[CoreIOT Web OTA] New firmware package assigned from Web UI!")
        print(f"Title: {fw_title} | Version: {fw_version} | Size: {shared.get('fw_size')} bytes")
        print(f"Checksum: {shared.get('fw_checksum')} ({shared.get('fw_checksum_algorithm')})")
        print(f"=======================================================\n")

        threading.Thread(target=self._perform_ota_update, args=(fw_title, fw_version, shared), daemon=True).start()

    def _perform_ota_update(self, fw_title: str, fw_version: str, shared: Dict[str, Any]):
        """Download firmware from CoreIOT and flash to ESP32-S3 via ArduinoOTA."""
        self.ota_updating = True
        try:
            print(f"[CoreIOT OTA] Step 1/4: Notifying CoreIOT: DOWNLOADING...")
            self.mqtt_client.publish(
                TELEMETRY_TOPIC,
                json.dumps({"current_fw_title": fw_title, "fw_state": "DOWNLOADING"}),
                qos=1,
            )

            if self.broker in ("localhost", "127.0.0.1"):
                download_url = f"http://{self.broker}:9090/api/v1/{self.token}/firmware?title={fw_title}&version={fw_version}"
            else:
                download_url = f"https://{self.broker}/api/v1/{self.token}/firmware?title={fw_title}&version={fw_version}"

            print(f"[CoreIOT OTA] Downloading firmware binary from: {download_url}")
            ota_dir = PROJECT_ROOT.parent / "01_Firmware_EndNode" / ".pio" / "build" / "yolo_uno_v101"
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
                if checksum_algo == "SHA256":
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

            self.mqtt_client.publish(TELEMETRY_TOPIC, json.dumps({"fw_state": "DOWNLOADED"}), qos=1)
            self.mqtt_client.publish(TELEMETRY_TOPIC, json.dumps({"fw_state": "VERIFIED"}), qos=1)

            print(f"[CoreIOT OTA] Step 3/4: Notifying CoreIOT: UPDATING. Flashing ESP32-S3...")
            self.mqtt_client.publish(TELEMETRY_TOPIC, json.dumps({"fw_state": "UPDATING"}), qos=1)

            espota_candidates = list(Path.home().glob(".platformio/**/espota.py"))
            espota_tool = str(espota_candidates[0]) if espota_candidates else None

            target_ip = self.esp32_ip or os.getenv("ESP32_IP")
            if not target_ip:
                raise RuntimeError("ESP32-S3 is not connected / Wi-Fi IP unavailable for OTA.")
            if not espota_tool:
                raise RuntimeError("PlatformIO espota.py tool not found; cannot flash ESP32-S3.")

            print(f"[CoreIOT OTA] Pushing binary over Wi-Fi via ArduinoOTA to {target_ip}:3232...")
            cmd = [sys.executable, espota_tool, "-i", target_ip, "-p", "3232", "-f", str(fw_file)]
            proc = subprocess.run(cmd, capture_output=True, text=True, timeout=90)
            if proc.returncode != 0:
                err_detail = (proc.stderr or proc.stdout or "").strip()
                raise RuntimeError(f"ArduinoOTA flash failed (exit code {proc.returncode}): {err_detail}")
            print(f"[CoreIOT OTA] Wireless ArduinoOTA flash succeeded!")

            time.sleep(3)
            self.current_fw_title = fw_title
            self.current_fw_version = fw_version
            print(f"\n=======================================================")
            print(f"[CoreIOT Web OTA] Step 4/4: Firmware update SUCCESS!")
            print(f"Device updated to: {self.current_fw_title} {self.current_fw_version}")
            print(f"=======================================================\n")
            self.mqtt_client.publish(
                TELEMETRY_TOPIC,
                json.dumps({
                    "current_fw_title": self.current_fw_title,
                    "current_fw_version": self.current_fw_version,
                    "fw_state": "UPDATED",
                }),
                qos=1,
            )

        except Exception as e:
            print(f"[CoreIOT OTA Failure] {e}")
            self.mqtt_client.publish(
                TELEMETRY_TOPIC,
                json.dumps({"fw_state": "FAILED", "fw_error": str(e)}),
                qos=1,
            )
        finally:
            self.ota_updating = False

    # --- Downstream Command Dispatcher ---
