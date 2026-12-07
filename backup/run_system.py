"""
BACKUP COPY of run_system.py (2026-12-07) - [B-08] local ThingsBoard in Docker (N07 not done).

Not imported by anything. The active run_system.py still contains all of this code, unchanged.
Lines inside existing functions are kept as comments (# |).
"""

# --- module constants ---
TB_LOCAL_HOST = "127.0.0.1"
TB_LOCAL_HTTP_PORT = 9090
TB_LOCAL_MQTT_PORT = 1883
TB_DASHBOARD_ID = "47c220e0-e55d-11f1-b536-af039a103c55"
TB_DEFAULT_LOCAL_URL = f"http://localhost:{TB_LOCAL_HTTP_PORT}/dashboards/{TB_DASHBOARD_ID}"


# --- function, after is_port_open() ---
def is_local_thingsboard_active() -> bool:
    """Check if local ThingsBoard container is active on both HTTP (9090) and MQTT (1883)."""
    return is_port_open(TB_LOCAL_HOST, TB_LOCAL_HTTP_PORT) and is_port_open(TB_LOCAL_HOST, TB_LOCAL_MQTT_PORT)


# --- launch_dashboards(): local ThingsBoard branch ---
# |         if tb_is_local:
# |             threading.Thread(
# |                 target=open_browser_when_ready,
# |                 args=(TB_LOCAL_HOST, TB_LOCAL_HTTP_PORT, tb_url, "ThingsBoard Industrial Dashboard (9090)"),
# |                 daemon=True
# |             ).start()
# |         else:

# --- main(): broker and ThingsBoard resolution ---
# |     # 2. Broker & ThingsBoard Resolution
# |     tb_local_active = is_local_thingsboard_active()
# |     if args.broker is not None:
# |         broker = args.broker
# |     else:
# |         broker = "127.0.0.1"
# |         if tb_local_active:
# |             print("[Hardware Info] Local ThingsBoard Docker detected and active (1883/9090).")
# |         else:
# |             print("[Hardware Info] Local ThingsBoard container starting up. Retaining 127.0.0.1.")
# |
# |     # 3. Resolve Dashboard URLs
# |     if args.tb_url:
# |         tb_url = args.tb_url
# |     elif broker in ("127.0.0.1", "localhost"):
# |         tb_url = TB_DEFAULT_LOCAL_URL
# |     else:
# |         tb_url = "https://app.coreiot.io"

# --- main(): launch_dashboards(...) argument ---
# |         tb_is_local=(broker in ("127.0.0.1", "localhost") and tb_local_active)
