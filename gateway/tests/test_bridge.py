import json

from rack_gateway.bridge import Bridge

DEVICES = frozenset({"rack01-main", "rack01-act"})


class FakeClient:
    def __init__(self):
        self.published = []
        self.subscribed = []

    def publish(self, topic, payload, qos=0):
        self.published.append((topic, json.loads(payload)))

    def subscribe(self, topic, qos=0):
        self.subscribed.append(topic)


def make_bridge():
    local, cloud = FakeClient(), FakeClient()
    return Bridge(local, cloud, DEVICES), local, cloud


def test_first_telemetry_connects_device_once():
    bridge, _, cloud = make_bridge()
    raw = b'{"ts":1,"temperature":27.4}'
    bridge.handle_local("rack/rack01-main/telemetry", raw)
    bridge.handle_local("rack/rack01-main/telemetry", raw)
    topics = [topic for topic, _ in cloud.published]
    assert topics == ["v1/gateway/connect", "v1/gateway/telemetry", "v1/gateway/telemetry"]


def test_status_offline_disconnects():
    bridge, _, cloud = make_bridge()
    bridge.handle_local("rack/rack01-main/status", b'{"online":true}')
    bridge.handle_local("rack/rack01-main/status", b'{"online":true}')
    bridge.handle_local("rack/rack01-main/status", b'{"online":false}')
    assert cloud.published == [
        ("v1/gateway/connect", {"device": "rack01-main"}),
        ("v1/gateway/disconnect", {"device": "rack01-main"}),
    ]


def test_unknown_device_is_dropped():
    bridge, _, cloud = make_bridge()
    bridge.handle_local("rack/evil/telemetry", b'{"temperature":1}')
    assert cloud.published == []


def test_rpc_is_forwarded_to_local_cmd():
    bridge, local, _ = make_bridge()
    rpc = {"device": "rack01-act", "data": {"id": 5, "method": "setRelay", "params": {"state": False}}}
    bridge.handle_cloud("v1/gateway/rpc", json.dumps(rpc).encode())
    assert local.published == [
        ("rack/rack01-act/cmd", {"id": 5, "method": "setRelay", "params": {"state": False}})
    ]


def test_rpc_for_unknown_device_cannot_inject_topic():
    bridge, local, _ = make_bridge()
    rpc = {"device": "rack01-act/#", "data": {"id": 5, "method": "setRelay"}}
    bridge.handle_cloud("v1/gateway/rpc", json.dumps(rpc).encode())
    assert local.published == []


def test_ack_becomes_rpc_reply():
    bridge, _, cloud = make_bridge()
    bridge.handle_local("rack/rack01-act/cmd/ack", b'{"id":5,"ok":true,"error":null}')
    assert cloud.published == [("v1/gateway/rpc", {"device": "rack01-act", "id": 5, "data": {"ok": True}})]


def test_cloud_reconnect_reannounces_online_devices():
    bridge, _, cloud = make_bridge()
    bridge.handle_local("rack/rack01-main/status", b'{"online":true}')
    cloud.published.clear()
    bridge.on_cloud_connected()
    assert cloud.subscribed == ["v1/gateway/rpc"]
    assert cloud.published == [("v1/gateway/connect", {"device": "rack01-main"})]


def test_bad_json_does_not_raise():
    bridge, _, cloud = make_bridge()
    bridge.handle_local("rack/rack01-main/telemetry", b"{oops")
    bridge.handle_cloud("v1/gateway/rpc", b"{oops")
    assert cloud.published == []
