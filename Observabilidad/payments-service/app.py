import asyncio
import random
import time
import uuid
from typing import Literal

from fastapi import FastAPI, HTTPException
from opentelemetry.trace import Status, StatusCode
from pydantic import BaseModel

from telemetry import setup_telemetry

app = FastAPI(
    title="Payments Service - E-Commerce",
    description="Microservicio de procesamiento de cobros bancarios con simulación de estados operativos.",
    version="1.0.0",
)

tracer, meter, logger = setup_telemetry(app, service_name="payments-service")

BANK_SLA_MS = 1000.0

# Métricas de negocio (OpenTelemetry Metrics -> Prometheus/Mimir)
payments_counter = meter.create_counter(
    name="ecommerce_payments_total",
    description="Total de transacciones de pago procesadas por resultado y modo",
    unit="1",
)
gateway_latency_histogram = meter.create_histogram(
    name="ecommerce_payment_gateway_latency_ms",
    description="Latencia de la pasarela bancaria en milisegundos",
    unit="ms",
)


class PaymentGatewayException(RuntimeError):
    """Excepción de negocio cuando el proveedor bancario rechaza o falla la conexión."""


class PaymentRequest(BaseModel):
    order_id: str
    customer_id: str
    amount: float
    payment_method: str = "credit_card"
    mode: Literal["ok", "slow", "error"] = "ok"


@app.get("/health")
async def health():
    return {"status": "healthy", "service": "payments-service"}


@app.post("/payments")
async def process_payment(payment: PaymentRequest):
    start_time = time.perf_counter()
    payment_id = f"PAY-{uuid.uuid4().hex[:8].upper()}"

    with tracer.start_as_current_span("bank-gateway-authorization") as gateway_span:
        gateway_span.set_attributes(
            {
                "order.id": payment.order_id,
                "payment.id": payment_id,
                "payment.customer_id": payment.customer_id,
                "payment.amount": payment.amount,
                "payment.method": payment.payment_method,
                "simulation.mode": payment.mode,
            }
        )

        logger.info(
            "Iniciando autorización de cobro con proveedor bancario",
            extra={
                "event": "payment_started",
                "order_id": payment.order_id,
                "payment_id": payment_id,
                "customer_id": payment.customer_id,
                "amount": payment.amount,
                "payment_method": payment.payment_method,
                "simulation_mode": payment.mode,
            },
        )

        # Escenario 1: Congestión bancaria con alta latencia (WARNING)
        if payment.mode == "slow":
            simulated_delay = random.uniform(2.2, 3.0)
            await asyncio.sleep(simulated_delay)
            latency_ms = round((time.perf_counter() - start_time) * 1000, 2)
            auth_code = f"AUTH-{random.randint(100000, 999999)}"

            gateway_span.set_attribute("payment.sla_breach", True)
            gateway_span.set_attribute("payment.gateway_latency_ms", latency_ms)

            payments_counter.add(
                1, {"status": "approved_slow", "mode": payment.mode, "payment_method": payment.payment_method}
            )
            gateway_latency_histogram.record(latency_ms, {"status": "approved_slow", "mode": payment.mode})

            logger.warning(
                "Congestión en pasarela bancaria: cobro aprobado con alta latencia sobre el umbral SLA",
                extra={
                    "event": "payment_high_latency",
                    "order_id": payment.order_id,
                    "payment_id": payment_id,
                    "customer_id": payment.customer_id,
                    "amount": payment.amount,
                    "authorization_code": auth_code,
                    "gateway_latency_ms": latency_ms,
                    "sla_threshold_ms": BANK_SLA_MS,
                    "simulation_mode": payment.mode,
                },
            )
            return {
                "payment_id": payment_id,
                "order_id": payment.order_id,
                "status": "approved_with_delay",
                "authorization_code": auth_code,
                "latency_ms": latency_ms,
            }

        # Escenario 2: Fallo / excepción crítica del proveedor de pagos (ERROR)
        if payment.mode == "error":
            await asyncio.sleep(random.uniform(0.08, 0.18))
            latency_ms = round((time.perf_counter() - start_time) * 1000, 2)

            try:
                raise PaymentGatewayException(
                    "Código E-503: Timeout y desconexión inesperada con el switch bancario emisor"
                )
            except PaymentGatewayException as exc:
                gateway_span.record_exception(exc)
                gateway_span.set_status(Status(StatusCode.ERROR, str(exc)))

                payments_counter.add(
                    1, {"status": "error", "mode": payment.mode, "payment_method": payment.payment_method}
                )
                gateway_latency_histogram.record(latency_ms, {"status": "error", "mode": payment.mode})

                logger.error(
                    "Excepción crítica en pasarela bancaria al autorizar el cobro",
                    exc_info=True,
                    extra={
                        "event": "payment_gateway_exception",
                        "order_id": payment.order_id,
                        "payment_id": payment_id,
                        "customer_id": payment.customer_id,
                        "amount": payment.amount,
                        "payment_method": payment.payment_method,
                        "error_code": "E-503",
                        "gateway_latency_ms": latency_ms,
                        "simulation_mode": payment.mode,
                    },
                )
                raise HTTPException(status_code=500, detail=str(exc))

        # Escenario 3: Operación normal exitosa (INFO)
        await asyncio.sleep(random.uniform(0.05, 0.14))
        latency_ms = round((time.perf_counter() - start_time) * 1000, 2)
        auth_code = f"AUTH-{random.randint(100000, 999999)}"
        gateway_span.set_attribute("payment.gateway_latency_ms", latency_ms)

        payments_counter.add(1, {"status": "approved", "mode": payment.mode, "payment_method": payment.payment_method})
        gateway_latency_histogram.record(latency_ms, {"status": "approved", "mode": payment.mode})

        logger.info(
            "Cobro autorizado exitosamente por la pasarela bancaria",
            extra={
                "event": "payment_approved",
                "order_id": payment.order_id,
                "payment_id": payment_id,
                "customer_id": payment.customer_id,
                "amount": payment.amount,
                "authorization_code": auth_code,
                "gateway_latency_ms": latency_ms,
                "simulation_mode": payment.mode,
            },
        )

        return {
            "payment_id": payment_id,
            "order_id": payment.order_id,
            "status": "approved",
            "authorization_code": auth_code,
            "latency_ms": latency_ms,
        }
