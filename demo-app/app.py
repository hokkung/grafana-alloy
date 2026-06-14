"""
Demo Flask app instrumented with OpenTelemetry.
Emits metrics, logs, and traces via OTLP to Alloy.
A background thread generates continuous traffic so dashboards populate immediately.
"""

import os
import time
import random
import logging
import threading

import requests
from flask import Flask, jsonify

# --- OpenTelemetry SDK imports -------------------------------------------------
from opentelemetry import trace, metrics
from opentelemetry.sdk.resources import Resource
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import BatchSpanProcessor
from opentelemetry.sdk.metrics import MeterProvider
from opentelemetry.sdk.metrics.export import PeriodicExportingMetricReader
from opentelemetry._logs import set_logger_provider
from opentelemetry.sdk._logs import LoggerProvider, LoggingHandler
from opentelemetry.sdk._logs.export import BatchLogRecordProcessor

from opentelemetry.exporter.otlp.proto.http.trace_exporter import OTLPSpanExporter
from opentelemetry.exporter.otlp.proto.http.metric_exporter import OTLPMetricExporter
from opentelemetry.exporter.otlp.proto.http._log_exporter import OTLPLogExporter

from opentelemetry.instrumentation.flask import FlaskInstrumentor
from opentelemetry.instrumentation.requests import RequestsInstrumentor
from opentelemetry.instrumentation.logging import LoggingInstrumentor

# ---------------------------------------------------------------------------
# Configuration
# ---------------------------------------------------------------------------
SERVICE_NAME = os.environ.get("OTEL_SERVICE_NAME", "demo-app")
OTLP_ENDPOINT = os.environ.get("OTEL_EXPORTER_OTLP_ENDPOINT", "http://alloy:4318")

resource = Resource.create(
    {
        "service.name": SERVICE_NAME,
        "service.version": "1.0.0",
        "deployment.environment": "local",
    }
)

# ---------------------------------------------------------------------------
# Tracing setup
# ---------------------------------------------------------------------------
tracer_provider = TracerProvider(resource=resource)
tracer_provider.add_span_processor(
    BatchSpanProcessor(OTLPSpanExporter(endpoint=f"{OTLP_ENDPOINT}/v1/traces"))
)
trace.set_tracer_provider(tracer_provider)
tracer = trace.get_tracer(__name__)

# ---------------------------------------------------------------------------
# Metrics setup
# ---------------------------------------------------------------------------
metric_reader = PeriodicExportingMetricReader(
    OTLPMetricExporter(endpoint=f"{OTLP_ENDPOINT}/v1/metrics"),
    export_interval_millis=5000,
)
meter_provider = MeterProvider(resource=resource, metric_readers=[metric_reader])
metrics.set_meter_provider(meter_provider)
meter = metrics.get_meter(__name__)

# ---------------------------------------------------------------------------
# Logging setup (OTLP + console)
# ---------------------------------------------------------------------------
logger_provider = LoggerProvider(resource=resource)
logger_provider.add_log_record_processor(
    BatchLogRecordProcessor(OTLPLogExporter(endpoint=f"{OTLP_ENDPOINT}/v1/logs"))
)
set_logger_provider(logger_provider)

# Install logging instrumentation BEFORE configuring handlers so trace_id /
# span_id are injected into every LogRecord that has an active span.
LoggingInstrumentor().instrument()

root_logger = logging.getLogger()
root_logger.setLevel(logging.INFO)


class _TraceContextFilter(logging.Filter):
    """Guarantee trace_id/span_id always exist for the console formatter.

    OTel's LoggingInstrumentor only sets these when a span is active. Werkzeug
    emits some log records (e.g. request-line logging) outside the span scope,
    which would crash a formatter referencing %(trace_id)s. This filter fills
    in a safe default ("0") so formatting never fails.
    """

    def filter(self, record):
        if not getattr(record, "trace_id", None):
            record.trace_id = "0"
        if not getattr(record, "span_id", None):
            record.span_id = "0"
        return True


_console = logging.StreamHandler()
_console.addFilter(_TraceContextFilter())
_console.setFormatter(
    logging.Formatter(
        "%(asctime)s [%(name)s] %(levelname)s "
        "trace_id=%(trace_id)s span_id=%(span_id)s %(message)s"
    )
)
root_logger.addHandler(_console)

_otlp_handler = LoggingHandler(logger_provider=logger_provider)
root_logger.addHandler(_otlp_handler)

logger = logging.getLogger("demo-app")

# ---------------------------------------------------------------------------
# Flask app + instrumentation
# ---------------------------------------------------------------------------
app = Flask(__name__)
FlaskInstrumentor().instrument_app(app)
RequestsInstrumentor().instrument()

# Custom application metrics
request_counter = meter.create_counter(
    "demo_app_requests_total",
    description="Total HTTP requests handled by the demo app",
)
error_counter = meter.create_counter(
    "demo_app_errors_total",
    description="Total simulated errors",
)
request_duration = meter.create_histogram(
    "demo_app_request_duration_seconds",
    description="Request processing duration in seconds",
    unit="s",
)

TRAFFIC_ROUTES = ["/", "/", "/", "/", "/", "/slow", "/error"]


@app.route("/")
def index():
    start = time.time()
    logger.info("serving index request")
    with tracer.start_as_current_span("db.simulated_query"):
        time.sleep(random.uniform(0.005, 0.03))
    duration = time.time() - start
    request_counter.add(1, {"http.route": "/"})
    request_duration.record(duration, {"http.route": "/"})
    return jsonify({"service": SERVICE_NAME, "status": "ok"})


@app.route("/slow")
def slow():
    start = time.time()
    logger.info("entering slow handler")
    with tracer.start_as_current_span("external_api_call"):
        time.sleep(random.uniform(0.2, 0.6))
    duration = time.time() - start
    request_counter.add(1, {"http.route": "/slow"})
    request_duration.record(duration, {"http.route": "/slow"})
    logger.info("slow handler completed in %.3fs", duration)
    return jsonify({"service": SERVICE_NAME, "status": "ok", "duration_s": round(duration, 3)})


@app.route("/error")
def error():
    logger.warning("about to trigger a simulated error")
    error_counter.add(1, {"http.route": "/error"})
    request_counter.add(1, {"http.route": "/error"})
    logger.error("simulated 500 error triggered!")
    return jsonify({"service": SERVICE_NAME, "status": "error"}), 500


@app.route("/health")
def health():
    return jsonify({"status": "healthy"})


# ---------------------------------------------------------------------------
# Background traffic generator
# ---------------------------------------------------------------------------
def _generate_traffic():
    """Continuously call the app to produce metrics, logs, and traces."""
    time.sleep(5)  # let the Flask server settle
    base_url = os.environ.get("DEMO_APP_URL", "http://127.0.0.1:5000")
    while True:
        try:
            route = random.choice(TRAFFIC_ROUTES)
            requests.get(f"{base_url}{route}", timeout=10)
        except Exception as exc:
            logger.warning("traffic generator error: %s", exc)
        time.sleep(random.uniform(0.15, 0.6))


threading.Thread(target=_generate_traffic, daemon=True).start()

if __name__ == "__main__":
    logger.info("starting %s on :5000 (OTLP -> %s)", SERVICE_NAME, OTLP_ENDPOINT)
    app.run(host="0.0.0.0", port=5000, threaded=True)