# Operational procedures

## Database backups

The production configuration uses separate PostgreSQL databases for application data and Keycloak.

Create logical backups using:

```bash
./deploy/backup.sh
```

The script generates timestamped PostgreSQL archives and SHA-256 checksums. Backup directories are excluded from Git and Docker build contexts.

Backups contain sensitive application and identity information. In an operational deployment, they should be transferred to protected, encrypted off-site storage.

## Restoration verification

Verify a backup by restoring both archives into an isolated PostgreSQL container:

```bash
./deploy/verify-backup.sh backups/BACKUP_DIRECTORY
```

An expected organisation UUID can optionally be supplied to verify that a known application record was recovered.

The verification procedure does not modify the running application databases.

## Notification recovery

Notification delivery records persist the delivery status, attempt count, last error and successful delivery timestamp.

If notification publication fails after incident creation, the incident remains committed and the publication failure is logged.

Pending deliveries can be investigated using the Django ORM, application logs and RabbitMQ queue information.

Before resubmitting a task, establish whether it has already been queued, scheduled for retry or executed. The system does not guarantee exactly-once email delivery.

## Service health

The liveness endpoint checks whether the HTTP application is running. The readiness endpoint additionally checks PostgreSQL connectivity.

Structured application logs, request identifiers and distributed traces support investigation of operational failures.

## Recovery limitations

The database archives represent separate logical snapshots. They do not include RabbitMQ queue state, deployment secrets or infrastructure configuration.

Scheduled backups, off-site storage, point-in-time recovery and complete disaster-recovery automation are outside the current implementation.