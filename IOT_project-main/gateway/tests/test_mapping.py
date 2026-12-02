import json

import pytest

from rack_gateway import mapping
from rack_gateway.mapping import MappingError


def test_parse_local_topic():
    assert mapping.parse_local_topic("rack/rack01-main/telemetry") == ("rack01-main", "telemetry")
    assert mapping.parse_local_topic("rack/rack01-act/cmd/ack") == ("rack01-act", "cmd/ack")
    with pytest.raises(MappingError):
        mapping.parse_local_topic("rack/rack01-main/cmd")


def test_telemetry_keeps_ts_and_drops_it_from_values():
    out = mapping.telemetry_to_cloud(
        "rack01-main", {"ts": 1764100000000, "temperature": 27.4, "humidity": 61.2}
    )
    assert out.topic == "v1/gateway/telemetry"
    assert json.loads(out.payload) == {
        "rack01-main": [
            {"ts": 1764100000000, "values": {"temperature": 27.4, "humidity": 61.2}}
        ]
    }


def test_telemetry_adds_ts_when_missing():
    out = mapping.telemetry_to_cloud("rack01-act", {"relay_state": True}, ts_now=42)
    assert json.loads(out.payload)["rack01-act"][0]["ts"] == 42


def test_telemetry_without_values_is_rejected():
    with pytest.raises(MappingError):
        mapping.telemetry_to_cloud("rack01-main", {"ts": 1})


def test_rpc_to_local():
    device, out = mapping.rpc_to_local(
        {"device": "rack01-act", "data": {"id": 1, "method": "setRelay", "params": {"state": True}}}
    )
    assert device == "rack01-act"
    assert out.topic == "rack/rack01-act/cmd"
    assert json.loads(out.payload) == {"id": 1, "method": "setRelay", "params": {"state": True}}


@pytest.mark.parametrize(
    "payload",
    [{}, {"device": "x"}, {"device": "x", "data": {"method": "m"}}, {"device": "x", "data": {"id": True, "method": "m"}}],
)
def test_bad_rpc_is_rejected(payload):
    with pytest.raises(MappingError):
        mapping.rpc_to_local(payload)


def test_ack_to_cloud():
    out = mapping.ack_to_cloud("rack01-act", {"id": 17, "ok": True, "error": None})
    assert out.topic == "v1/gateway/rpc"
    assert json.loads(out.payload) == {"device": "rack01-act", "id": 17, "data": {"ok": True}}


def test_ack_with_error_keeps_error():
    out = mapping.ack_to_cloud("rack01-act", {"id": 3, "ok": False, "error": "espnow timeout"})
    assert json.loads(out.payload)["data"] == {"ok": False, "error": "espnow timeout"}


def test_decode_rejects_non_object():
    with pytest.raises(MappingError):
        mapping.decode_json_object(b"[1,2]")
    with pytest.raises(MappingError):
        mapping.decode_json_object(b"not json")
