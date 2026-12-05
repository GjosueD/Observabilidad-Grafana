import os
import time
import uuid
from typing import Literal

import httpx
from fastapi import FastAPI, HTTPException
from opentelemetry import trace
from opentelemetry.trace import Status, StatusCode
from pydantic import BaseModel

from telemetry import setup_telemetry

app = FastAPI(
    title="Orders Service - E-Commerce",
    description="Microservicio de recepción y orquestación de pedidos instrumentado con OpenTelemetry.",
    version="1.0.0",
)

tracer, meter, logger = setup_telemetry(app, service_name="orders-service")

PAYMENTS_SERVICE_URL = os.getenv("PAYMENTS_SERVICE_URL", "http://payments-service:8002")
SLA_THRESHOLD_MS = 1000.0

# Métricas de negocio (OpenTelemetry Metrics -> Prometheus/Mimir)
orders_counter = meter.create_counter(
    name="ecommerce_orders_total",
    description="Número total de pedidos procesados por estado y modo",
    unit="1",
)
orders_revenue_counter = meter.create_counter(
    name="ecommerce_orders_revenue_usd_total",
    description="Monto acumulado en USD de pedidos completados exitosamente",
    unit="USD",
)
order_duration_histogram = meter.create_histogram(
    name="ecommerce_order_processing_duration_ms",
    description="Tiempo total de procesamiento de un pedido en milisegundos",
    unit="ms",
)

ORDERS_DB: list[dict] = []


class OrderRequest(BaseModel):
    customer_id: str = "CLI-1042"
    product: str = "Monitor Ultrawide 34"
    quantity: int = 1
    unit_price: float = 420.00
    payment_method: str = "credit_card"
    mode: Literal["ok", "slow", "error"] = "ok"


@app.get("/health")
async def health():
    return {"status": "healthy", "service": "orders-service"}


@app.get("/orders")
async def list_orders():
    return {"count": len(ORDERS_DB), "orders": ORDERS_DB[-20:]}


@app.post("/orders", status_code=201)
async def create_order(order: OrderRequest):
    start_time = time.perf_counter()
    order_id = f"ORD-{uuid.uuid4().hex[:8].upper()}"
    total_amount = round(order.quantity * order.unit_price, 2)

    current_span = trace.get_current_span()
    span_ctx = current_span.get_span_context()
    trace_id = f"{span_ctx.trace_id:032x}" if span_ctx.is_valid else "no-trace"

    current_span.set_attributes(
        {
            "order.id": order_id,
            "order.customer_id": order.customer_id,
            "order.product": order.product,
            "order.quantity": order.quantity,
            "order.total_amount": total_amount,
            "order.payment_method": order.payment_method,
            "simulation.mode": order.mode,
        }
    )

    # 1. Validación de negocio
    with tracer.start_as_current_span("validate-order") as val_span:
        val_span.set_attribute("order.id", order_id)
        if order.quantity <= 0 or order.unit_price <= 0:
            logger.warning(
                "Pedido rechazado por datos inválidos (cantidad o precio no positivo)",
                extra={
                    "event": "order_validation_failed",
                    "order_id": order_id,
                    "customer_id": order.customer_id,
                    "quantity": order.quantity,
                    "unit_price": order.unit_price,
                },
            )
            orders_counter.add(1, {"status": "invalid", "mode": order.mode, "payment_method": order.payment_method})
            raise HTTPException(status_code=400, detail="La cantidad y el precio unitario deben ser mayores a cero.")

        if total_amount >= 2000.0:
            logger.warning(
                "Pedido de alto valor detectado: se marca para revisión preventiva antifraude",
                extra={
                    "event": "high_value_order_warning",
                    "order_id": order_id,
                    "customer_id": order.customer_id,
                    "total_amount": total_amount,
                    "product": order.product,
                },
            )

    logger.info(
        "Pedido recibido y validado; iniciando solicitud de cobro en payments-service",
        extra={
            "event": "order_received",
            "order_id": order_id,
            "customer_id": order.customer_id,
            "product": order.product,
            "quantity": order.quantity,
            "total_amount": total_amount,
            "payment_method": order.payment_method,
            "simulation_mode": order.mode,
        },
    )

    # 2. Comunicación distribuida con payments-service
    payment_payload = {
        "order_id": order_id,
        "customer_id": order.customer_id,
        "amount": total_amount,
        "payment_method": order.payment_method,
        "mode": order.mode,
    }

    try:
        async with httpx.AsyncClient(timeout=10.0) as client:
            response = await client.post(f"{PAYMENTS_SERVICE_URL}/payments", json=payment_payload)
    except httpx.RequestError as exc:
        elapsed_ms = round((time.perf_counter() - start_time) * 1000, 2)
        current_span.record_exception(exc)
        current_span.set_status(Status(StatusCode.ERROR, f"Error de red hacia payments-service: {exc}"))
        orders_counter.add(1, {"status": "failed", "mode": order.mode, "payment_method": order.payment_method})
        order_duration_histogram.record(elapsed_ms, {"status": "failed", "mode": order.mode})
        logger.error(
            "No fue posible conectar con payments-service",
            exc_info=True,
            extra={
                "event": "payments_service_unreachable",
                "order_id": order_id,
                "customer_id": order.customer_id,
                "total_amount": total_amount,
                "elapsed_ms": elapsed_ms,
            },
        )
        raise HTTPException(status_code=503, detail="Servicio de pagos no disponible temporalmente.")

    elapsed_ms = round((time.perf_counter() - start_time) * 1000, 2)

    # Manejo de error reportado por payments-service
    if response.status_code >= 400:
        error_detail = response.json().get("detail", "Fallo desconocido en pasarela de pagos")
        err = RuntimeError(f"Fallo en cobro del pedido {order_id}: {error_detail}")
        current_span.record_exception(err)
        current_span.set_status(Status(StatusCode.ERROR, error_detail))

        orders_counter.add(1, {"status": "failed", "mode": order.mode, "payment_method": order.payment_method})
        order_duration_histogram.record(elapsed_ms, {"status": "failed", "mode": order.mode})

        logger.error(
            "Error al procesar el pago del pedido en payments-service",
            extra={
                "event": "order_payment_failed",
                "order_id": order_id,
                "customer_id": order.customer_id,
                "product": order.product,
                "total_amount": total_amount,
                "upstream_status": response.status_code,
                "error_detail": error_detail,
                "elapsed_ms": elapsed_ms,
                "simulation_mode": order.mode,
            },
        )
        raise HTTPException(
            status_code=502,
            detail={
                "message": "No se pudo completar el pedido por un error en el servicio de pagos.",
                "order_id": order_id,
                "upstream_error": error_detail,
                "trace_id": trace_id,
            },
        )

    payment_data = response.json()

    # Detección de problemas de latencia (SLA > 1000 ms)
    if elapsed_ms > SLA_THRESHOLD_MS:
        current_span.set_attribute("sla.violated", True)
        logger.warning(
            "Pedido completado con alta latencia: se superó el umbral SLA esperado",
            extra={
                "event": "order_sla_warning",
                "order_id": order_id,
                "payment_id": payment_data.get("payment_id"),
                "customer_id": order.customer_id,
                "total_amount": total_amount,
                "elapsed_ms": elapsed_ms,
                "sla_threshold_ms": SLA_THRESHOLD_MS,
                "simulation_mode": order.mode,
            },
        )

    orders_counter.add(1, {"status": "completed", "mode": order.mode, "payment_method": order.payment_method})
    orders_revenue_counter.add(total_amount, {"payment_method": order.payment_method})
    order_duration_histogram.record(elapsed_ms, {"status": "completed", "mode": order.mode})

    record = {
        "order_id": order_id,
        "status": "completed",
        "customer_id": order.customer_id,
        "product": order.product,
        "quantity": order.quantity,
        "total_amount": total_amount,
        "payment": payment_data,
        "processing_time_ms": elapsed_ms,
        "trace_id": trace_id,
    }
    ORDERS_DB.append(record)

    logger.info(
        "Pedido confirmado y pagado exitosamente",
        extra={
            "event": "order_completed",
            "order_id": order_id,
            "payment_id": payment_data.get("payment_id"),
            "customer_id": order.customer_id,
            "product": order.product,
            "total_amount": total_amount,
            "elapsed_ms": elapsed_ms,
            "simulation_mode": order.mode,
        },
    )

    return record
