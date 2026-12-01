"""Gateway settings, read from environment variables (or a git-ignored .env file).

Variables (placeholders only, never commit real values):
    LOCAL_MQTT_HOST=127.0.0.1
    LOCAL_MQTT_PORT=1883
    LOCAL_MQTT_TLS=0
    LOCAL_MQTT_USERNAME=gateway
    LOCAL_MQTT_PASSWORD=<LOCAL_MQTT_PASSWORD>
    COREIOT_HOST=<COREIOT_HOST>
    COREIOT_PORT=1883
    COREIOT_TLS=0
    COREIOT_GATEWAY_TOKEN=<COREIOT_GATEWAY_TOKEN>
    GATEWAY_DEVICES=rack01-main,rack01-act
    LOG_LEVEL=INFO
"""

from __future__ import annotations

import os
from dataclasses import dataclass

from dotenv import load_dotenv


class ConfigError(RuntimeError):
    pass


@dataclass(frozen=True)
class BrokerConfig:
    host: str
    port: int
    username: str
    password: str
    client_id: str
    use_tls: bool


@dataclass(frozen=True)
class GatewayConfig:
    local: BrokerConfig
    cloud: BrokerConfig
    devices: frozenset[str]
    log_level: str


def _required(name: str) -> str:
    value = os.environ.get(name, "").strip()
    if not value or value.startswith("<"):
        raise ConfigError(f"missing setting {name} (see rack_gateway/config.py)")
    return value


def _flag(name: str, default: str) -> bool:
    return os.environ.get(name, default).strip().lower() in ("1", "true", "yes")


def load_config(env_file: str | None = ".env") -> GatewayConfig:
    if env_file:
        load_dotenv(env_file)
    local = BrokerConfig(
        host=os.environ.get("LOCAL_MQTT_HOST", "127.0.0.1"),
        port=int(os.environ.get("LOCAL_MQTT_PORT", "1883")),
        username=_required("LOCAL_MQTT_USERNAME"),
        password=_required("LOCAL_MQTT_PASSWORD"),
        client_id=os.environ.get("LOCAL_MQTT_CLIENT_ID", "rack-gateway"),
        use_tls=_flag("LOCAL_MQTT_TLS", "0"),
    )
    cloud = BrokerConfig(
        host=_required("COREIOT_HOST"),
        port=int(os.environ.get("COREIOT_PORT", "1883")),
        # ThingsBoard-style auth: the gateway access token is the MQTT username.
        username=_required("COREIOT_GATEWAY_TOKEN"),
        password="",
        client_id=os.environ.get("COREIOT_CLIENT_ID", "rack-gateway"),
        use_tls=_flag("COREIOT_TLS", "0"),
    )
    devices = frozenset(
        name.strip() for name in _required("GATEWAY_DEVICES").split(",") if name.strip()
    )
    return GatewayConfig(
        local=local,
        cloud=cloud,
        devices=devices,
        log_level=os.environ.get("LOG_LEVEL", "INFO").upper(),
    )
