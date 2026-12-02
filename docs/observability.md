# Observability

The service uses structured logging, request correlation and distributed tracing to support troubleshooting and operational investigation.

## Structured logging

Application logs are emitted as JSON and include contextual information relevant to each event.

HTTP request logs include request identifiers, methods, paths, response statuses and request durations. Background task logs include task identifiers, incident identifiers, delivery statuses, retry attempts and error types.

## Request correlation

Every incoming HTTP request receives an application-generated UUID, returned to the client through the `X-Request-ID` response header.

The identifier is stored in request-local context and included in application logs throughout the request lifecycle.

## Distributed tracing

OpenTelemetry instruments Django, Psycopg and Celery, allowing operations to be traced across HTTP request handling, database interactions and asynchronous task execution.

Traces are exported using OTLP/HTTP to Jaeger.

Enable tracing by setting `OTEL_TRACING_ENABLED=true` and recreating the application containers.

The local Jaeger interface is available at http://127.0.0.1:16686.

## Health checks

The application exposes two endpoints:

- `GET /api/health/` — verifies that the HTTP application is running.
- `GET /api/ready/` — verifies that the application can communicate with PostgreSQL.

These endpoints support container health checks and automated deployment verification.

## Design considerations

The observability implementation prioritises structured logs and distributed tracing. A dedicated metrics collection and visualisation platform was considered but omitted to keep the operational complexity proportionate to the scale of the service.