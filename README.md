# Local Observability Stack with Grafana Alloy

A complete, self-contained observability stack running on your laptop. **Grafana Alloy** collects **metrics + logs + traces** and ships them to **Prometheus + Loki + Tempo**, all visualized in **Grafana** with pre-provisioned dashboards.

## Architecture

```
  demo-app (Flask + OpenTelemetry)
       │  OTLP (metrics + logs + traces)
       ▼
  Grafana Alloy  ◄── single ingest point :4317 / :4318
       │
       ├──► Prometheus  (metrics)
       ├──► Loki         (logs)
       └──► Tempo        (traces)
                │
                ▼
            Grafana  (auto-provisioned datasources + dashboards)
```

## Quick start

```bash
docker compose up -d --build
```

Then open:
| URL | What |
|-----|------|
| http://localhost:3000 | **Grafana** (admin/admin, anonymous admin also enabled) |
| http://localhost:12345 | Alloy UI (live pipeline view) |
| http://localhost:9090 | Prometheus |
| http://localhost:3200 | Tempo UI |
| http://localhost:8080 | Demo app |
| http://localhost:3100/ready | Loki health |

## Dashboards

In Grafana, open **Dashboards → Observability**. Four dashboards are auto-provisioned:

1. **Overview** — request rate, error %, p95 latency, uptime, live logs.
2. **HTTP Metrics** — QPS by route, error breakdown, latency histogram + heatmap.
3. **Logs** — log volume, error counts, full log streams (with trace_id links to Tempo).
4. **Traces** — span metrics from Tempo's metrics-generator + Tempo trace search.

The demo app continuously generates traffic against itself, so dashboards populate within ~30 seconds.

## Demo app endpoints

| Endpoint | Behavior |
|----------|----------|
| `GET /` | Fast success (~5–30 ms). |
| `GET /slow` | Simulates a slow downstream call (~200–600 ms). |
| `GET /error` | Returns HTTP 500 and increments error metrics. |
| `GET /health` | Health check. |

## Sending telemetry from your own apps

Any app on your laptop can push OTLP telemetry to Alloy. Point your OpenTelemetry SDK at:

```
OTEL_EXPORTER_OTLP_ENDPOINT=http://localhost:4318   # HTTP
# or
OTEL_EXPORTER_OTLP_ENDPOINT=http://localhost:4317    # gRPC
```

The signals route automatically: metrics → Prometheus, logs → Loki, traces → Tempo.

## Useful commands

```bash
# start everything
docker compose up -d --build

# tail all logs
docker compose logs -f

# tail one service
docker compose logs -f alloy

# check status
docker compose ps

# stop the stack (keeps data)
docker compose down

# full reset (deletes all stored metrics/logs/traces)
docker compose down -v
```

## File layout

```
.
├── docker-compose.yml              # all services
├── alloy/config.alloy              # Alloy collector pipeline
├── prometheus/prometheus.yml       # Prometheus config
├── loki/loki-config.yml            # Loki single-binary config
├── tempo/tempo.yml                 # Tempo + metrics-generator config
├── demo-app/                       # Flask app emitting all 3 signals
│   ├── app.py
│   ├── requirements.txt
│   └── Dockerfile
└── grafana/
    ├── provisioning/
    │   ├── datasources/datasources.yml
    │   └── dashboards/dashboards.yml
    └── dashboards/
        ├── overview.json
        ├── http-metrics.json
        ├── logs.json
        └── traces.json
```

## Ports

| Port | Service |
|------|---------|
| 3000 | Grafana |
| 12345 | Alloy UI |
| 4317 / 4318 | Alloy OTLP (gRPC / HTTP) |
| 9090 | Prometheus |
| 3100 | Loki |
| 3200 | Tempo |
| 8080 | Demo app |
