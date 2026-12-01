"""Bridge between the local Mosquitto broker and CoreIOT (T08)."""

from __future__ import annotations

import logging
import threading
from typing import Any, Protocol

from . import mapping
from .mapping import MappingError, Outgoing

log = logging.getLogger("rack_gateway")

QOS = 1


class MqttPublisher(Protocol):
    def publish(self, topic: str, payload: str, qos: int = 0) -> Any: ...

    def subscribe(self, topic: str, qos: int = 0) -> Any: ...


class Bridge:
    def __init__(self, local: MqttPublisher, cloud: MqttPublisher, devices: frozenset[str]) -> None:
        self._local = local
        self._cloud = cloud
        self._devices = devices
        self._online: set[str] = set()
        self._lock = threading.Lock()

    def on_local_connected(self) -> None:
        for topic in mapping.LOCAL_SUBSCRIPTIONS:
            self._local.subscribe(topic, qos=QOS)
        log.info("local broker connected, subscribed to %s", ", ".join(mapping.LOCAL_SUBSCRIPTIONS))

    def on_cloud_connected(self) -> None:
        self._cloud.subscribe(mapping.CLOUD_RPC, qos=QOS)
        with self._lock:
            online = sorted(self._online)
        for device in online:
            self._send_cloud(mapping.connect_message(device))
        log.info("CoreIOT connected, re-announced %d device(s)", len(online))

    def handle_local(self, topic: str, raw: bytes) -> None:
        try:
            device, kind = mapping.parse_local_topic(topic)
            if device not in self._devices:
                log.warning("dropped message from unknown device %r", device)
                return
            data = mapping.decode_json_object(raw)
            if kind == "telemetry":
                self._ensure_connected(device)
                self._send_cloud(mapping.telemetry_to_cloud(device, data))
            elif kind == "status":
                self._set_online(device, mapping.status_is_online(data))
            else:
                self._send_cloud(mapping.ack_to_cloud(device, data))
        except MappingError as exc:
            log.warning("bad local message on %s: %s", topic, exc)

    def handle_cloud(self, topic: str, raw: bytes) -> None:
        if topic != mapping.CLOUD_RPC:
            log.debug("ignored CoreIOT topic %s", topic)
            return
        try:
            device, command = mapping.rpc_to_local(mapping.decode_json_object(raw))
        except MappingError as exc:
            log.warning("bad RPC from CoreIOT: %s", exc)
            return
        # The device name becomes part of a local topic, so only known names are allowed.
        if device not in self._devices:
            log.warning("dropped RPC for unknown device %r", device)
            return
        self._local.publish(command.topic, command.payload, qos=QOS)
        log.info("RPC -> %s %s", command.topic, command.payload)

    def _ensure_connected(self, device: str) -> None:
        with self._lock:
            if device in self._online:
                return
            self._online.add(device)
        self._send_cloud(mapping.connect_message(device))

    def _set_online(self, device: str, online: bool) -> None:
        with self._lock:
            changed = (device in self._online) != online
            if online:
                self._online.add(device)
            else:
                self._online.discard(device)
        if not changed:
            return
        message = mapping.connect_message(device) if online else mapping.disconnect_message(device)
        self._send_cloud(message)
        log.info("device %s is %s", device, "online" if online else "offline")

    def _send_cloud(self, message: Outgoing) -> None:
        self._cloud.publish(message.topic, message.payload, qos=QOS)
        log.debug("cloud <- %s %s", message.topic, message.payload)
