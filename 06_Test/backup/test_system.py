"""
BACKUP COPY of tests from 06_Test/test_system.py (2026-12-07).

Not collected by unittest discover (no __init__.py) or pytest (see conftest.py here).
The active 06_Test/test_system.py still contains these tests, unchanged.
They use the imports and setup at the top of 06_Test/test_system.py.
"""


# [B-04] BLE transport
class TestBLEGatewayAdapter(unittest.TestCase):
    def test_ble_adapter_queue_and_parsing(self):
        """Verify BLE Gateway Adapter queue management, command transmission, and telemetry normalization."""
        adapter = BLEGatewayAdapter(target_name="YoloUNO_FireNode")

        raw_json = '{"smoke": 210, "flame": 0, "temp": 27.2, "humi": 47, "risk": 15.0, "status": "SAFE"}'
        adapter.rx_queue.put(raw_json)

        received_line = adapter.read_line(timeout=0.5)
        self.assertEqual(received_line, raw_json)

        payload = parse_uart_payload(received_line)
        self.assertIsNotNone(payload)
        self.assertEqual(payload["smoke"], 210)
        self.assertEqual(payload["flame"], 0)
        self.assertEqual(payload["temperature"], 27.2)
        self.assertEqual(payload["humidity"], 47)
        self.assertEqual(payload["tinyml_risk"], 15.0)
        self.assertEqual(payload["status"], "SAFE")

        adapter.connected = True
        success = adapter.write_command({"servo": 90, "led": 1})
        self.assertTrue(success)
        self.assertFalse(adapter.tx_queue.empty())
        cmd_tx = adapter.tx_queue.get_nowait()
        self.assertIn('"servo": 90', cmd_tx)

        adapter.close()


# [B-05/B-06] OTA firmware binaries (T14)
class TestOTAFirmwareIntegrity(unittest.TestCase):
    def test_firmware_binaries_exist_and_header_valid(self):
        """Verify OTA firmware binaries exist, have size > 800 KB, valid ESP32 magic byte, and MD5 checksums."""
        firmware_dir = GATEWAY_ROOT.parent / "01_Firmware_EndNode"
        fw_v101 = firmware_dir / "firmware_v1.0.1.bin"
        fw_v102 = firmware_dir / "firmware_v1.0.2.bin"

        self.assertTrue(fw_v101.exists(), "firmware_v1.0.1.bin must exist")
        self.assertTrue(fw_v102.exists(), "firmware_v1.0.2.bin must exist")

        for fw_path in (fw_v101, fw_v102):
            data = fw_path.read_bytes()
            self.assertGreaterEqual(len(data), 800 * 1024, f"{fw_path.name} binary size must exceed 800 KB")
            self.assertEqual(data[0], 0xE9, f"{fw_path.name} must start with ESP32 magic byte 0xE9")
            md5_hash = hashlib.md5(data).hexdigest()
            self.assertEqual(len(md5_hash), 32)
            self.assertTrue(all(c in "0123456789abcdef" for c in md5_hash))

        self.assertNotEqual(fw_v101.read_bytes(), fw_v102.read_bytes())


# [B-10] T13 notification log - partial copy: only this test method
class TestEmergencyNotificationDispatch(unittest.TestCase):
    def test_tier4_email_dispatch_log_and_recipients(self):
        """Verify dispatch_customer_notifications outputs 4-tier indicators and all 3 recipient emails."""
        with patch("hardware_gateway.LocalGateway.EmbeddedWebMonitor"), \
             patch("hardware_gateway.LocalGateway.OfflineBufferRepository"):
            gw = LocalHardwareGateway(web_port=0)

            test_payload = {
                "smoke": 350.0,
                "temperature": 55.4,
                "flame": 1,
                "tinyml_risk": 92.5
            }

            gw.dispatch_customer_notifications(test_payload, force=True)

            log_file = GATEWAY_ROOT.parent / "03_CoreIOT_Config" / "email_dispatch_log.txt"
            self.assertTrue(log_file.exists(), "email_dispatch_log.txt must exist")

            with open(log_file, "r", encoding="utf-8") as f:
                content = f.read()

            self.assertIn("CRITICAL FIRE HAZARD", content)
            self.assertIn("customera@gmail.com", content)
            self.assertIn("customerb@gmail.com", content)
            self.assertIn("customerc@gmail.com", content)
            self.assertIn("[Tier 1 - ESP32 Hardware]", content)
            self.assertIn("[Tier 2 - Local Gateway]", content)
            self.assertIn("[Tier 3 - ThingsBoard Cloud]", content)
            self.assertIn("[Tier 4 - Customer Dispatch]", content)
            self.assertIn("Servo Door GPIO 5 Closed 180 deg", content)
