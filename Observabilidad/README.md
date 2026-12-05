# Práctica: Observabilidad en Sistemas Distribuidos (Stack Grafana LGTM + OpenTelemetry)

Ejemplo práctico y reproducible de **observabilidad integral (Logs, Métricas y Trazas Distribuidas)** en una arquitectura de microservicios de comercio electrónico desarrollada con **Python (FastAPI)**, instrumentada con **OpenTelemetry** y monitoreada mediante el **Stack Grafana LGTM** (`grafana/otel-lgtm`: **L**oki, **G**rafana, **T**empo y Prometheus/**M**imir) sobre **Docker Compose**.

---

## 1. Justificación de la Herramienta Seleccionada

Se seleccionó el **Stack Grafana LGTM junto con OpenTelemetry** utilizando la imagen oficial todo-en-uno `grafana/otel-lgtm` por las siguientes razones prácticas:

- **100 % reproducible en local con Docker Compose**: no requiere cuentas en la nube, tarjetas de crédito, licencias ni llaves de API externas.
- **Estándar abierto (OpenTelemetry)**: desacopla la instrumentación del código respecto al backend de almacenamiento mediante el protocolo estándar **OTLP HTTP** (`4318`) y **gRPC** (`4317`).
- **Correlación nativa de los tres pilares de la observabilidad**:
  - **Logs estructurados (Grafana Loki)**: indexación por servicio y severidad (`INFO`, `WARNING`, `ERROR`) con atributos de negocio y `trace_id`.
  - **Métricas (Prometheus / Mimir)**: contadores de pedidos, ingresos aprobados e histogramas de latencia por modo de operación.
  - **Trazas distribuidas (Grafana Tempo)**: seguimiento extremo a extremo entre microservicios mediante propagación automática del contexto `traceparent` (W3C Trace Context).
  - **Visualización unificada (Grafana)**: dashboard preconfigurado y vista *Explore* pre-conectada desde el arranque.

---

## 2. Arquitectura del Caso Práctico (E-Commerce)

El sistema simula el flujo real de compra y autorización bancaria de un comercio electrónico dividido en dos microservicios independientes que se comunican por HTTP REST:

```mermaid
flowchart LR
    Client["Cliente / simulate_traffic.py"] -->|"POST /orders (8001)"| Orders["orders-service (FastAPI)"]
    Orders -->|"POST /payments (8002)<br/>W3C traceparent"| Payments["payments-service (FastAPI)"]
    Orders -.->|"OTLP HTTP (4318)<br/>Logs, Métricas, Trazas"| LGTM["otel-lgtm<br/>(OTel Collector + Loki + Tempo + Prometheus)"]
    Payments -.->|"OTLP HTTP (4318)<br/>Logs, Métricas, Trazas"| LGTM
    LGTM --> Grafana["Grafana UI (:3000)"]
```

| Servicio | Puerto Host | Responsabilidad Principal |
| :--- | :---: | :--- |
| `orders-service` | `8001` | Recibe pedidos (`POST /orders`), valida datos y reglas antifraude, mide SLA, registra métricas comerciales e invoca a `payments-service`. |
| `payments-service` | `8002` | Procesa el cobro bancario (`POST /payments`) permitiendo simular operaciones exitosas (`ok`), congestión bancaria con alta latencia (`slow`) y excepciones críticas (`error`). |
| `otel-lgtm` | `3000`, `4317`, `4318` | Colector OpenTelemetry + almacenamiento en Loki, Tempo y Prometheus + interfaz Grafana con dashboard aprovisionado automáticamente. |

---

## 3. Cumplimiento de Requerimientos

1. **Dos servicios comunicándose entre sí**: `orders-service` consume `POST http://payments-service:8002/payments` usando `httpx` instrumentado con OpenTelemetry.
2. **Logs estructurados**: ambos servicios utilizan un formateador JSON (`StructuredJsonFormatter`) que emite registros estructurados tanto por consola como vía OTLP hacia **Loki**, incluyendo `timestamp`, `level`, `service`, `message`, `trace_id`, `span_id` y campos contextuales.
3. **Niveles de severidad (`INFO`, `WARNING`, `ERROR`)**:
   - `INFO`: recepción de pedidos válidos, inicio de autorización bancaria y confirmación de cobros exitosos (`mode="ok"`).
   - `WARNING`: pedidos con cantidad/precio inválido (`HTTP 400`), compras de alto valor (`>= $2000` USD) y violación del umbral SLA (`> 1000 ms`) por congestión bancaria (`mode="slow"`).
   - `ERROR`: excepción crítica en pasarela bancaria (`PaymentGatewayException` código `E-503` en `mode="error"`) con traza de pila completa (`exc_info=True`) y fallo aguas arriba en `orders-service` (`HTTP 502`).
4. **Información contextual en cada operación**: cada log y span registra `order_id`, `payment_id`, `customer_id`, `product`, `quantity`, `total_amount`, `payment_method`, `simulation_mode` y `elapsed_ms` / `gateway_latency_ms`.

---

## 4. Estructura del Proyecto

```text
Observabilidad/
├── docker-compose.yml
├── simulate_traffic.py
├── README.md
├── grafana/
│   ├── dashboards-provisioning.yaml
│   └── ecommerce-observability.json
├── orders-service/
│   ├── Dockerfile
│   ├── requirements.txt
│   ├── telemetry.py
│   └── app.py
├── payments-service/
│   ├── Dockerfile
│   ├── requirements.txt
│   ├── telemetry.py
│   └── app.py
└── docs/
    └── screenshots/
        ├── 01-swagger-orders-service.png
        ├── 02-grafana-dashboard.png
        ├── 03-grafana-loki-logs.png
        ├── 04-grafana-tempo-trace-slow.png
        └── 05-grafana-tempo-trace-error.png
```

---

## 5. Instrucciones de Instalación, Configuración y Ejecución

### Requisitos previos
- **Docker** y **Docker Compose** instalados y en ejecución.
- *(Opcional)* **Python 3.10+** en el host si se desea ejecutar el script generador de tráfico `simulate_traffic.py` (solo usa librería estándar, sin instalar paquetes extra).

### Paso 1: Clonar el repositorio y ubicarse en la carpeta
```bash
git clone https://github.com/GjosueD/Observabilidad-Grafana.git
cd Observabilidad
```

### Paso 2: Construir y levantar todo el entorno con Docker Compose
```bash
docker compose up -d --build
```

Verificar que los tres contenedores estén activos:
```bash
docker compose ps
```

Accesos disponibles:
- **Grafana (Dashboard principal autoprovisionado)**: http://localhost:3000 *(acceso directo habilitado; credenciales por defecto: `admin` / `admin`)*
- **Swagger UI `orders-service`**: http://localhost:8001/docs
- **Swagger UI `payments-service`**: http://localhost:8002/docs

### Paso 3: Simular operaciones exitosas, problemas de latencia y excepciones

#### Opción A — Script automático con todos los escenarios (recomendado)
```bash
python simulate_traffic.py
```

#### Opción B — Peticiones individuales manuales (`curl`)

1. **Operación exitosa (`mode: "ok"` -> `INFO`)**:
```bash
curl -X POST http://localhost:8001/orders \
  -H "Content-Type: application/json" \
  -d '{"customer_id":"CLI-101","product":"Teclado Mecanico","quantity":2,"unit_price":85.5,"payment_method":"credit_card","mode":"ok"}'
```

2. **Problema de latencia / congestión bancaria (`mode: "slow"` -> `WARNING`, > 2.2 s)**:
```bash
curl -X POST http://localhost:8001/orders \
  -H "Content-Type: application/json" \
  -d '{"customer_id":"CLI-318","product":"Monitor Ultrawide 34","quantity":1,"unit_price":499.99,"payment_method":"credit_card","mode":"slow"}'
```

3. **Excepción crítica del proveedor de pagos (`mode: "error"` -> `ERROR`, HTTP 502 / E-503)**:
```bash
curl -X POST http://localhost:8001/orders \
  -H "Content-Type: application/json" \
  -d '{"customer_id":"CLI-777","product":"Silla Ergonomica","quantity":1,"unit_price":320.0,"payment_method":"credit_card","mode":"error"}'
```

### Paso 4: Inspeccionar logs estructurados JSON por consola
```bash
docker compose logs -f orders-service payments-service
```

Ejemplo real de salida estructurada JSON correlacionada por `trace_id`:
```json
{"timestamp": "2026-12-05T04:13:58.909056+00:00", "level": "WARNING", "service": "payments-service", "message": "Congestión en pasarela bancaria: cobro aprobado con alta latencia sobre el umbral SLA", "trace_id": "735951aabc90d37a090ae56a62483a57", "span_id": "915a98b7023315bc", "event": "payment_high_latency", "order_id": "ORD-8CEC95A8", "payment_id": "PAY-ED5B637B", "customer_id": "CLI-415", "amount": 1150.0, "authorization_code": "AUTH-855035", "gateway_latency_ms": 2267.33, "sla_threshold_ms": 1000.0, "simulation_mode": "slow"}
```

### Paso 5: Detener el entorno
```bash
docker compose down
```

---

## 6. Capturas de Pantalla y Análisis de Observabilidad

### 6.1 API del Microservicio de Pedidos (`orders-service` en Swagger UI)
Documentación interactiva OpenAPI expuesta en `http://localhost:8001/docs` mostrando el esquema contextual del pedido y el parámetro `mode` (`ok`, `slow`, `error`):

![Swagger UI de orders-service](./docs/screenshots/01-swagger-orders-service.png)

---

### 6.2 Dashboard Unificado en Grafana (Métricas, Logs y Trazas)
Al abrir `http://localhost:3000`, Grafana carga automáticamente el tablero **E-Commerce Observabilidad (Orders & Payments)** donde se observan en conjunto:
- Contadores de negocio: pedidos completados, pagos lentos (`WARNING`), errores/excepciones (`ERROR`) e ingresos aprobados en USD.
- Distribución temporal por estado/modo y comparativa de latencia p95 (`modo slow` superando los 2.5 s frente a `~150 ms` del modo normal).
- Flujo en vivo de logs estructurados desde **Loki** y tabla de trazas distribuidas desde **Tempo**.

![Dashboard general en Grafana](./docs/screenshots/02-grafana-dashboard.png)

---

### 6.3 Exploración de Logs Estructurados y Niveles de Severidad en Loki
En **Explore -> Loki** (`{service_name=~"orders-service|payments-service"}`), se visualiza el histograma de volumen segregado por nivel (`info`, `warning`, `error`) junto con el cuerpo JSON estructurado y los atributos contextuales (`order_id`, `customer_id`, `product`, `total_amount`, `upstream_status`, `error_detail` y `trace_id`):

![Logs estructurados en Grafana Loki](./docs/screenshots/03-grafana-loki-logs.png)

---

### 6.4 Análisis de Problemas de Latencia en Tempo (`mode: "slow"`)
Al inspeccionar una traza del escenario `slow` en **Explore -> Tempo**, la cascada (*waterfall*) permite identificar inmediatamente el cuello de botella entre servicios: de los `2.69 s` totales en `orders-service` (`POST /orders`), `2.66 s` corresponden al span `bank-gateway-authorization` dentro de `payments-service`:

![Traza distribuida con alta latencia en Tempo](./docs/screenshots/04-grafana-tempo-trace-slow.png)

---

### 6.5 Análisis de Excepciones Propagadas entre Microservicios en Tempo (`mode: "error"`)
En una traza del escenario `error`, Tempo resalta en rojo los spans fallidos tanto en `payments-service` (`bank-gateway-authorization`, donde se registra la excepción `PaymentGatewayException: Código E-503`) como su propagación hacia `orders-service` (`HTTP 502`), permitiendo diagnosticar la causa raíz exacta con un clic en **Related logs**:

![Traza distribuida con excepción crítica en Tempo](./docs/screenshots/05-grafana-tempo-trace-error.png)
