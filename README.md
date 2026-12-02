# Incident Management Service

A multi-tenant REST API for managing operational and security incidents within organisations. Users can register incidents, assign responsibility, track their progress and collaborate through comments, with access controlled by their role within each organisation.

I built this as an independent backend engineering project to explore how an application can be designed, secured, tested and delivered beyond the initial implementation of its business logic. The service is API-only, with an emphasis on access control, reliable background processing and operational visibility.

## Features

- Organisation-level data isolation and role-based access control (RBAC).
- OpenID Connect authentication through Keycloak, with JWT signature, issuer, audience and expiry validation.
- Incident creation, severity classification, assignment, comments and validated status transitions.
- Transactional audit logging for incident creation, status changes and comments.
- Asynchronous email notifications using Celery and RabbitMQ, with retry backoff, persistent delivery tracking and duplicate-delivery checks.
- Structured JSON logging, request correlation and OpenTelemetry distributed tracing.
- Automated testing, vulnerability scanning, deployment verification and container image publication.

## Architecture

```mermaid
flowchart TD
    Client[API client] -->|HTTPS| Proxy[Caddy]
    Proxy -->|API requests| API[Django / Gunicorn]
    Proxy -->|Authentication| KC[Keycloak]
    KC --> KDB[(Keycloak PostgreSQL)]
    API -->|JWT signing keys| KC
    API --> DB[(Application PostgreSQL)]
    API -->|Publish after commit| MQ[RabbitMQ]
    MQ --> Worker[Celery worker]
    Worker --> DB
    Worker --> Mail[Email backend]
    API -.->|Traces| Jaeger[Jaeger]
    Worker -.->|Traces| Jaeger
```

The diagram shows the production configuration. In local development, the API and Keycloak are accessible directly on localhost without Caddy.

The application is a modular Django monolith with a separate background worker. PostgreSQL holds application data, including organisation memberships, incidents, comments, audit events and notification delivery records. Keycloak handles authentication; authorisation is enforced by the application rather than delegated to the identity provider.

Docker Compose manages the service processes and their dependencies. The API, Celery worker and one-off migration process use the same application image with different commands. This keeps the code and dependencies consistent across all three processes.

### Technology stack

| Area | Technologies |
| --- | --- |
| API | Python, Django, Django REST Framework, Gunicorn |
| Database | PostgreSQL, Django ORM |
| Authentication | Keycloak, OpenID Connect, PyJWT |
| Background processing | Celery, RabbitMQ |
| Observability | Structured logging, OpenTelemetry, Jaeger |
| Testing and tooling | pytest, pytest-django, pytest-cov, Ruff, uv |
| Deployment and delivery | Docker, Docker Compose, Caddy, GitHub Actions, GHCR |

## Access control

Roles are assigned per organisation, not globally. A user can therefore have different permissions in different organisations.

| Permission | Viewer | Analyst | Administrator |
| --- | :---: | :---: | :---: |
| View incidents, comments and incident audit events | Yes | Yes | Yes |
| Create and update incidents | No | Yes | Yes |
| Add comments | No | Yes | Yes |
| Manage organisation memberships | No | No | Yes |

Incident lookups are scoped to the requesting user's organisation memberships. Write operations perform additional role checks, and serializers prevent clients from changing protected fields such as the incident's organisation or creator. Incident assignments are restricted to users within the same organisation.

Incidents progress through `open → investigating → resolved → closed`. A resolved incident can return to investigation; a closed incident is terminal.

Authentication and tenant isolation are covered by automated regression tests. Isolation is enforced at the application layer, using scoped queries and permission checks against a shared database.

## Background processing and reliability

When an incident is created, the incident, audit event and notification delivery record are written within a single database transaction. A Celery task is published after the transaction commits, ensuring the worker does not attempt to read uncommitted data.

The worker retrieves the delivery record, identifies the organisation's administrators and sends an email notification. Delivery records store the current status, attempt count, last error and successful delivery timestamp. Transient email failures trigger bounded retries with exponential backoff; tasks that have already reached a final state are skipped.

The implementation reduces duplicate notifications but does not guarantee exactly-once delivery. A crash between sending an email and recording its success, or concurrent execution of the same delivery, can still cause duplicates. A broker-publication failure after the database commit can also leave a pending delivery without an automatically scheduled task.

## Running locally

### Requirements

- Docker with Docker Compose v2
- Git
- Python 3.14 and [uv](https://docs.astral.sh/uv/) for running tests and development commands outside Docker (not required to start the containerised stack)

Clone the repository and create the local environment file:

```bash
git clone https://github.com/AmosAlk/incident-management-service.git
cd incident-management-service
cp .env.example .env
```

Set `DJANGO_SECRET_KEY`, `POSTGRES_PASSWORD`, `KEYCLOAK_BOOTSTRAP_ADMIN_PASSWORD` and `RABBITMQ_PASSWORD` in `.env`. For example, generate a different secret for each value using `openssl rand -hex 32`. Hexadecimal passwords also avoid URL-encoding issues in the current RabbitMQ connection string. Do not commit `.env`.

Build the application image and start the stack:

```bash
docker compose build api
docker compose up -d
docker compose ps -a
```

Compose starts PostgreSQL, RabbitMQ, Keycloak and Jaeger, applies the Django database migrations and then starts the API and Celery worker. The `migrate` container is expected to exit with code 0 after completion.

Check that the application is running and can connect to PostgreSQL:

```bash
curl http://127.0.0.1:8000/api/health/
curl http://127.0.0.1:8000/api/ready/
```

The expected responses are `{"status":"ok"}` and `{"status":"ready"}` respectively.

| Service | Local address |
| --- | --- |
| REST API | http://127.0.0.1:8000/api/ |
| Keycloak | http://127.0.0.1:8081 |
| RabbitMQ management | http://127.0.0.1:15672 |
| Jaeger | http://127.0.0.1:16686 |

The default email backend prints notifications to the worker logs rather than sending emails externally.

### Authentication and initial organisation

Health and readiness checks can be used immediately. To use the authenticated endpoints, configure Keycloak and create the first organisation membership. The repository does not currently include an automated realm import.

1. Sign in to the Keycloak administration console using the bootstrap credentials in `.env`.
2. Create the `incident-ops` realm. Configure an OpenID Connect client for your API testing tool, using the authorisation code flow with PKCE and an appropriate redirect URI. Add an audience mapper so that the access token contains `incident-ops-api` in its `aud` claim.
3. Create a test user with an email address, obtain an access token and send a `GET /api/incidents/` request with that token. Successful authentication creates the corresponding local user record; the list will be empty until the user belongs to an organisation.
4. Bootstrap the organisation and its first administrator through the Django shell. Organisation creation is not exposed as a public API endpoint.

```bash
docker compose exec api python manage.py shell
```

```python
from identity.models import ExternalIdentity
from organisations.models import Organisation, OrganisationMembership

identity = ExternalIdentity.objects.get(
    issuer="http://127.0.0.1:8081/realms/incident-ops",
    subject="REPLACE_WITH_KEYCLOAK_USER_SUB",
)
organisation = Organisation.objects.create(name="Example Organisation")
OrganisationMembership.objects.create(
    organisation=organisation,
    user=identity.user,
    role=OrganisationMembership.Role.ADMINISTRATOR,
)
print(organisation.pk)
```

Use the `sub` claim from the test user's access token. Additional memberships can then be managed through the membership API.

To stop the stack, run `docker compose down`. Named volumes preserve database and broker data between runs. Adding `-v` removes those volumes and should only be used when intentionally resetting the environment.

## API

Protected endpoints expect an `Authorization: Bearer <access-token>` header. Incidents, organisations and membership records use UUIDs as identifiers.

| Method | Endpoint | Description |
| --- | --- | --- |
| GET | `/api/health/` | Application liveness |
| GET | `/api/ready/` | Database readiness; returns 503 if unavailable |
| GET, POST | `/api/incidents/` | List accessible incidents or create an incident |
| GET, PATCH | `/api/incidents/{id}/` | Retrieve or update an incident |
| GET, POST | `/api/incidents/{id}/comments/` | List or add comments |
| GET | `/api/incidents/{id}/audit-events/` | Read the incident audit trail |
| GET, POST | `/api/organisations/{id}/memberships/` | List or create memberships |
| GET, PATCH, DELETE | `/api/organisations/{id}/memberships/{membership_id}/` | Retrieve, change or remove a membership |

For example, create an incident with a valid access token and the organisation UUID obtained during setup:

```bash
curl -X POST http://127.0.0.1:8000/api/incidents/ \
  -H "Authorization: Bearer $ACCESS_TOKEN" \
  -H "Content-Type: application/json" \
  -d "{
    \"organisation\": \"$ORGANISATION_ID\",
    \"title\": \"Database connection failures\",
    \"description\": \"Intermittent connection failures affecting the API.\",
    \"severity\": \"high\"
  }"
```

New incidents start with the status `open`. The creator is derived from the authenticated user rather than supplied by the client.

## Deployment

The deployment uses three Compose files:

| File | Purpose |
| --- | --- |
| [`compose.yaml`](compose.yaml) | Shared services, environment configuration, volumes and start-up dependencies |
| [`compose.override.yaml`](compose.override.yaml) | Local image builds, localhost ports and development-mode Keycloak |
| [`compose.production.yaml`](compose.production.yaml) | Released application image, Caddy, HTTPS and production-mode Keycloak with a separate PostgreSQL database |

The production configuration keeps the API, databases and message broker off publicly published ports. Caddy is the entry point for API and authentication traffic, terminates HTTPS and forwards requests over Docker's internal network. The public API route excludes Django's admin interface. The API health check verifies database readiness, and API and worker start-up depend on successful migrations and a healthy RabbitMQ instance.

The multi-stage [Dockerfile](Dockerfile) uses locked runtime dependencies and runs Gunicorn as a non-root user. Deployment can use an image published to GitHub Container Registry rather than building from source on the server.

### Production configuration

Create a separate environment file:

```bash
cp .env.production.example .env.production
chmod 600 .env.production
```

Fill in the secrets, `API_HOST`, `AUTH_HOST`, `PROXY_BIND_IP` and `APP_IMAGE`. The example defaults to a local HTTPS rehearsal using `api.localhost`, `auth.localhost` and the locally built image. For a server deployment, use real DNS names, an appropriate proxy bind address and a released image reference (preferably a digest).

For a local HTTPS rehearsal, build the image and run the release script:

```bash
docker compose build api
./deploy/release.sh incident-management-service:local --local
```

Stop the development stack first if its published ports conflict with the production rehearsal. The default production project name, `incident-production`, keeps its volumes isolated from the development stack. Caddy uses its local certificate authority for local HTTPS; the verification script obtains the authority's certificate and verifies HTTPS requests. Public certificate issuance requires valid DNS and network access to Caddy.

To deploy a published release instead, supply its image reference:

```bash
./deploy/release.sh ghcr.io/amosalk/incident-management-service:sha-COMMIT_SHA
```

Replace `COMMIT_SHA` with the full commit SHA of a published release, or use an image digest for an immutable reference. The script pulls the image, starts supporting services, stops the existing application processes, applies migrations, starts the API and worker, and runs deployment verification. If the registry package is private, authenticate before deploying.

To roll back, redeploy a previously published compatible image. An image rollback does not reverse database migrations, so schema compatibility must be checked first. See [deployment and release management](docs/deployment.md) for details.

The production identity database starts empty and needs its own realm, client and initial membership configuration. This configuration is a deployment foundation, not a fully provisioned public production service. Before exposing it publicly, review identity-provider administration access, proxy trust, secret management and recovery procedures.

## Testing and CI/CD

The test suite covers authentication, tenant isolation, role permissions, incident transitions, comments, audit events, background tasks, throttling, logging and readiness checks.

With the local `.env` configured and the Compose PostgreSQL service running, execute the checks from the repository root:

```bash
uv sync --frozen
uv run ruff check .
uv run python manage.py check
uv run python manage.py makemigrations --check --dry-run
uv run pytest --cov=. --cov-report=term-missing
```

The [GitHub Actions workflow](.github/workflows/ci.yml) runs Ruff, Django system checks, migration validation and pytest with coverage against PostgreSQL. Python dependencies are audited with pip-audit and the built application image is scanned with Trivy. Vulnerability findings are reported rather than used as strict release gates.

The application image is deployed to an isolated production-style Docker Compose environment before publication. Automated smoke tests check HTTPS routing, application liveness, database readiness, Keycloak availability and Celery worker connectivity. The temporary environment is removed afterwards.

Pull requests build and verify the image without publishing it. Successful pushes to `main` publish the verified image to `ghcr.io/amosalk/incident-management-service` with a full commit SHA tag and a `latest` tag. This implements continuous integration and continuous delivery; deployment to a persistent server is initiated separately.

## Observability

Every Django request receives an application-generated request ID, returned in the `X-Request-ID` response header. Structured logs contain correlation fields for HTTP requests and background tasks, including trace and span identifiers when tracing is enabled.

To follow the API and worker logs:

```bash
docker compose logs -f api worker
```

Set `OTEL_TRACING_ENABLED=true` in `.env` and recreate the containers to enable distributed tracing. OpenTelemetry instruments Django, Psycopg and Celery, exporting traces over OTLP/HTTP to Jaeger.

HTTP request logs include the method, path, response status and duration. Notification logs include task and delivery identifiers, retry attempts and delivery outcomes. Health and readiness endpoints provide lightweight checks for deployment verification.

## Operational recovery

The production deployment includes scripts for creating logical PostgreSQL backups of the application and Keycloak databases.

```bash
./deploy/backup.sh
```

Backups include SHA-256 checksums and can be verified by restoring both archives into an isolated PostgreSQL container:

```bash
./deploy/verify-backup.sh backups/BACKUP_DIRECTORY
```

The restoration procedure verifies database contents without modifying the running service. See the [operational procedures](docs/operations.md) for further details.

## Repository structure

```text
config/             Django settings, middleware, Celery and observability
identity/           OIDC authentication and external identities
organisations/      Organisation memberships and role management
incidents/          Incident API, models, comments and notification tasks
auditlog/           Audit events and incident audit API
test/               Automated tests
deploy/             Reverse proxy, release and verification scripts
docs/               Design and security documentation
.github/workflows/  CI and container publication
```

Further documentation: [project scope](docs/scope.md), [threat model](docs/threat-model.md), [security configuration](docs/security-configuration.md), [observability](docs/observability.md) and [deployment](docs/deployment.md).

## Limitations and future improvements

The service uses a single-server Docker Compose architecture. This keeps operational complexity proportionate to the scale of the project, but does not provide high availability or guarantee zero-downtime deployments.

Potential improvements include:

- Automated identity-provider bootstrapping.
- Stronger notification delivery guarantees through a transactional outbox.
- Scheduled and encrypted off-site backups.
- Shared-cache rate limiting across application processes.
- Deployment and rollback validation on a persistent server.