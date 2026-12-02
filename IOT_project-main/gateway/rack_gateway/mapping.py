"""Pure translation between local MQTT (rack/...) and the CoreIOT gateway API.

Topics and payloads follow docs/data_contract.md v0.1, sections 3 and 5.
"""

from __future__ import annotations

import json
import re
import time
from dataclasses import dataclass
from typing import Any

LOCAL_SUBSCRIPTIONS = (
    "rack/+/telemetry",
    "rack/+/status",
    "rack/+/cmd/ack",
)

CLOUD_CONNECT = "v1/gateway/connect"
CLOUD_DISCONNECT = "v1/gateway/disconnect"
CLOUD_TELEMETRY = "v1/gateway/telemetry"
CLOUD_RPC = "v1/gateway/rpc"

_LOCAL_TOPIC = re.compile(r"^rack/(?P<device>[^/]+)/(?P<kind>telemetry|status|cmd/ack)$")


@dataclass(frozen=True)
class Outgoing:
    topic: str
    payload: str


class MappingError(ValueError):
    pass


def now_ms() -> int:
    return int(time.time() * 1000)


def parse_local_topic(topic: str) -> tuple[str, str]:
    match = _LOCAL_TOPIC.match(topic)
    if match is None:
        raise MappingError(f"unknown local topic: {topic}")
    return match.group("device"), match.group("kind")


def decode_json_object(raw: bytes) -> dict[str, Any]:
    try:
        data = json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise MappingError(f"invalid JSON: {exc}") from exc
    if not isinstance(data, dict):
        raise MappingError("payload must be a JSON object")
    return data


def _dump(data: dict[str, Any]) -> str:
    return json.dumps(data, separators=(",", ":"))


def telemetry_to_cloud(device: str, data: dict[str, Any], ts_now: int | None = None) -> Outgoing:
    ts = data.get("ts")
    if not isinstance(ts, int) or isinstance(ts, bool) or ts <= 0:
        ts = ts_now if ts_now is not None else now_ms()
    values = {key: value for key, value in data.items() if key != "ts"}
    if not values:
        raise MappingError("telemetry has no values")
    return Outgoing(CLOUD_TELEMETRY, _dump({device: [{"ts": ts, "values": values}]}))


def status_is_online(data: dict[str, Any]) -> bool:
    online = data.get("online")
    if not isinstance(online, bool):
        raise MappingError("status needs a boolean 'online'")
    return online


def connect_message(device: str) -> Outgoing:
    return Outgoing(CLOUD_CONNECT, _dump({"device": device}))


def disconnect_message(device: str) -> Outgoing:
    return Outgoing(CLOUD_DISCONNECT, _dump({"device": device}))


def rpc_to_local(data: dict[str, Any]) -> tuple[str, Outgoing]:
    device = data.get("device")
    request = data.get("data")
    if not isinstance(device, str) or not isinstance(request, dict):
        raise MappingError("RPC needs 'device' and 'data'")
    rpc_id = request.get("id")
    method = request.get("method")
    if not isinstance(rpc_id, int) or isinstance(rpc_id, bool) or not isinstance(method, str):
        raise MappingError("RPC data needs integer 'id' and string 'method'")
    command = {"id": rpc_id, "method": method, "params": request.get("params", {})}
    return device, Outgoing(f"rack/{device}/cmd", _dump(command))


def ack_to_cloud(device: str, data: dict[str, Any]) -> Outgoing:
    rpc_id = data.get("id")
    ok = data.get("ok")
    if not isinstance(rpc_id, int) or isinstance(rpc_id, bool) or not isinstance(ok, bool):
        raise MappingError("ack needs integer 'id' and boolean 'ok'")
    reply: dict[str, Any] = {"ok": ok}
    if data.get("error") is not None:
        reply["error"] = data["error"]
    return Outgoing(CLOUD_RPC, _dump({"device": device, "id": rpc_id, "data": reply}))
