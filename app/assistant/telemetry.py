"""Traces da aplicação, exportados por OTLP/HTTP para o OpenTelemetry Collector (ADR 0005).

Só o Collector exporta para o Jaeger. A aplicação decide o que capturar; o Collector é a última barreira antes do
backend (redige CPF e salário de qualquer atributo, em qualquer ambiente).
"""

from opentelemetry import trace
from opentelemetry.exporter.otlp.proto.http.trace_exporter import OTLPSpanExporter
from opentelemetry.sdk.resources import Resource
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import BatchSpanProcessor

from . import config


def setup() -> None:
    resource = Resource.create({"service.name": config.OTEL_SERVICE_NAME,
                                "deployment.environment.name": config.APP_ENV})
    provider = TracerProvider(resource=resource)
    exporter = OTLPSpanExporter(endpoint=f"{config.OTEL_EXPORTER_OTLP_ENDPOINT}/v1/traces")
    provider.add_span_processor(BatchSpanProcessor(exporter, schedule_delay_millis=1000))
    trace.set_tracer_provider(provider)


tracer = trace.get_tracer("assistant")


def record_content(span, key: str, value) -> None:
    """Conteúdo (pergunta, mensagens ao modelo, resposta) só vai ao trace em development.

    Fica num único lugar para a política ser uma só: qualquer ambiente diferente de `development` não captura nada.
    """
    if config.CAPTURE_CONTENT:
        span.set_attribute(key, value)
