"""
Local IoT Gateway package (T08, T09, T10, T15).

Modules:
    config            broker, topics, thresholds, .env loading
    main              command-line entry point (python -m gateway)
    core.gateway      LocalHardwareGateway orchestration
    transport         USB UART adapter and telemetry parser
    cloud             CoreIOT MQTT callbacks, RPC handling, OTA manager
    storage           SQLite WAL offline buffer
    ai                Isolation Forest anomaly detector
    alarm             alarm state and hazard event log
    web               local SCADA web monitor (port 5050)
"""
