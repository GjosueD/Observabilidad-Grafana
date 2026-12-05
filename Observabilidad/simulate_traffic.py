"""
Script generador de tráfico para probar los escenarios de observabilidad:
- Operación exitosa (mode="ok") -> Logs INFO + métricas de ingresos + traza rápida
- Pedido de alto valor (total >= 2000) -> Log WARNING antifraude + cobro exitoso
- Problema de latencia / congestión bancaria (mode="slow") -> Logs WARNING + violación SLA (>2s)
- Excepción crítica en proveedor de pagos (mode="error") -> Logs ERROR + Span Exception (HTTP 502)
- Validación fallida (cantidad inválida) -> Log WARNING + HTTP 400
"""

import json
import time
import urllib.error
import urllib.request

ORDERS_URL = "http://localhost:8001/orders"

SCENARIOS = [
    {
        "label": "1. Compra normal exitosa (INFO)",
        "payload": {
            "customer_id": "CLI-101",
            "product": "Teclado Mecánico RGB",
            "quantity": 2,
            "unit_price": 85.50,
            "payment_method": "credit_card",
            "mode": "ok",
        },
    },
    {
        "label": "2. Compra normal exitosa (INFO)",
        "payload": {
            "customer_id": "CLI-204",
            "product": "Mouse Inalámbrico Pro",
            "quantity": 1,
            "unit_price": 65.00,
            "payment_method": "debit_card",
            "mode": "ok",
        },
    },
    {
        "label": "3. Pedido de alto valor + cobro exitoso (WARNING antifraude + INFO)",
        "payload": {
            "customer_id": "CLI-509",
            "product": "Workstation RTX Server",
            "quantity": 1,
            "unit_price": 2450.00,
            "payment_method": "credit_card",
            "mode": "ok",
        },
    },
    {
        "label": "4. Congestión bancaria / Alta latencia > 2.2s (WARNING SLA)",
        "payload": {
            "customer_id": "CLI-318",
            "product": "Monitor Ultrawide 34",
            "quantity": 1,
            "unit_price": 499.99,
            "payment_method": "credit_card",
            "mode": "slow",
        },
    },
    {
        "label": "5. Excepción en proveedor de pagos E-503 (ERROR)",
        "payload": {
            "customer_id": "CLI-777",
            "product": "Silla Ergonómica Ejecutiva",
            "quantity": 1,
            "unit_price": 320.00,
            "payment_method": "credit_card",
            "mode": "error",
        },
    },
    {
        "label": "6. Pedido con cantidad inválida (WARNING validación HTTP 400)",
        "payload": {
            "customer_id": "CLI-888",
            "product": "Auriculares Studio",
            "quantity": 0,
            "unit_price": 120.00,
            "payment_method": "debit_card",
            "mode": "ok",
        },
    },
    {
        "label": "7. Compra exitosa adicional (INFO)",
        "payload": {
            "customer_id": "CLI-912",
            "product": "SSD NVMe 2TB",
            "quantity": 2,
            "unit_price": 159.90,
            "payment_method": "transfer",
            "mode": "ok",
        },
    },
    {
        "label": "8. Segunda congestión bancaria con alta latencia (WARNING SLA)",
        "payload": {
            "customer_id": "CLI-415",
            "product": "Laptop Desarrollo 16GB",
            "quantity": 1,
            "unit_price": 1150.00,
            "payment_method": "credit_card",
            "mode": "slow",
        },
    },
    {
        "label": "9. Segunda excepción crítica de pasarela bancaria (ERROR)",
        "payload": {
            "customer_id": "CLI-603",
            "product": "Tablet Gráfica Pro",
            "quantity": 1,
            "unit_price": 610.00,
            "payment_method": "credit_card",
            "mode": "error",
        },
    },
]


def send_order(label: str, payload: dict) -> None:
    print(f"\n>>> Ejecutando: {label}")
    data = json.dumps(payload).encode("utf-8")
    req = urllib.request.Request(
        ORDERS_URL,
        data=data,
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=15) as resp:
            body = json.loads(resp.read().decode("utf-8"))
            print(
                f"    [HTTP {resp.status}] order_id={body.get('order_id')} "
                f"tiempo={body.get('processing_time_ms')}ms trace_id={body.get('trace_id')}"
            )
    except urllib.error.HTTPError as err:
        err_body = err.read().decode("utf-8")
        print(f"    [HTTP {err.code}] Respuesta de error controlado: {err_body}")
    except Exception as exc:
        print(f"    [FALLO CONEXIÓN] {exc}")


if __name__ == "__main__":
    print("=== Iniciando simulación de tráfico distribuido (Orders -> Payments) ===")
    for item in SCENARIOS:
        send_order(item["label"], item["payload"])
        time.sleep(0.5)
    print("\n=== Simulación finalizada. Revisa Grafana en http://localhost:3000 ===")
