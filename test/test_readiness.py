from unittest.mock import patch

import pytest
from django.db import OperationalError
from django.test import Client


@pytest.mark.django_db
def test_readiness_when_database_available(
    client: Client,
) -> None:
    response = client.get("/api/ready/")

    assert response.status_code == 200
    assert response.json() == {"status": "ready"}


@pytest.mark.django_db
def test_readiness_when_database_unavailable(
    client: Client,
) -> None:
    with patch(
        "config.views.connection.cursor",
        side_effect=OperationalError("Database unavailable"),
    ):
        response = client.get("/api/ready/")

    assert response.status_code == 503
    assert response.json() == {"status": "unavailable"}
