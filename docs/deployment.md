# Deployment and release management

## Releases

Application images are built, scanned and deployed to an isolated Compose environment in GitHub Actions. Successful builds on the main branch are published to GitHub Container Registry.

Images are tagged using the corresponding Git commit SHA.

## Deployment

Configure `.env.production` and run the release script from the repository root:

```bash
./deploy/release.sh ghcr.io/amosalk/incident-management-service:sha-COMMIT_SHA
```

The script validates the configuration, obtains the application image, starts supporting infrastructure, stops the existing application processes, applies database migrations, starts the new API and worker, and verifies the deployment.

Image digests are preferred when an immutable reference is required.

## Verification

The deployment verification script checks application liveness, database readiness, HTTPS routing, identity-provider availability and Celery worker connectivity.

A failed verification causes the deployment script to exit unsuccessfully and requires investigation.

## Rollback

Record the currently deployed image reference before performing an upgrade.

If a release needs to be rolled back, redeploy the previous image using the release script.

Before rolling back, confirm that the previous application version is compatible with the current database schema. Redeploying an older application image does not reverse database migrations.

## Limitations

The deployment process permits brief downtime during application replacement and database migrations.

Vulnerability scans initially operate as reporting mechanisms rather than strict release gates.

GitHub Actions verifies deployment in an isolated environment. Deployment to a persistent server is initiated separately using the release script.