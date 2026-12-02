"""Run the gateway: python -m rack_gateway"""

from __future__ import annotations

import logging
import signal
import sys
import threading

import paho.mqtt.client as mqtt

from .bridge import Bridge
from .config import BrokerConfig, ConfigError, load_config

log = logging.getLogger("rack_gateway")


def make_client(broker: BrokerConfig) -> mqtt.Client:
    client = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2, client_id=broker.client_id)
    client.username_pw_set(broker.username, broker.password or None)
    if broker.use_tls:
        client.tls_set()
    client.reconnect_delay_set(min_delay=1, max_delay=30)
    return client


def main() -> int:
    try:
        config = load_config()
    except ConfigError as exc:
        print(f"config error: {exc}", file=sys.stderr)
        return 2
    logging.basicConfig(
        level=config.log_level,
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
    )

    local = make_client(config.local)
    cloud = make_client(config.cloud)
    bridge = Bridge(local, cloud, config.devices)

    def on_local_connect(client, userdata, flags, reason_code, properties):
        if reason_code == 0:
            bridge.on_local_connected()
        else:
            log.error("local broker refused connection: %s", reason_code)

    def on_cloud_connect(client, userdata, flags, reason_code, properties):
        if reason_code == 0:
            bridge.on_cloud_connected()
        else:
            log.error("CoreIOT refused connection: %s", reason_code)

    def on_disconnect_factory(name: str):
        def on_disconnect(client, userdata, flags, reason_code, properties):
            log.warning("%s disconnected: %s (auto reconnect)", name, reason_code)

        return on_disconnect

    local.on_connect = on_local_connect
    local.on_disconnect = on_disconnect_factory("local broker")
    local.on_message = lambda c, u, msg: bridge.handle_local(msg.topic, msg.payload)
    cloud.on_connect = on_cloud_connect
    cloud.on_disconnect = on_disconnect_factory("CoreIOT")
    cloud.on_message = lambda c, u, msg: bridge.handle_cloud(msg.topic, msg.payload)

    cloud.connect_async(config.cloud.host, config.cloud.port, keepalive=60)
    local.connect_async(config.local.host, config.local.port, keepalive=60)
    cloud.loop_start()
    local.loop_start()
    log.info("gateway started for devices: %s", ", ".join(sorted(config.devices)))

    stop = threading.Event()
    signal.signal(signal.SIGINT, lambda *_: stop.set())
    signal.signal(signal.SIGTERM, lambda *_: stop.set())
    stop.wait()

    log.info("stopping gateway")
    local.disconnect()
    cloud.disconnect()
    local.loop_stop()
    cloud.loop_stop()
    return 0


if __name__ == "__main__":
    sys.exit(main())
