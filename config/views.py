from django.db import DatabaseError, connection
from django.http import HttpRequest, HttpResponse, JsonResponse
from django.views.decorators.http import require_GET
from prometheus_client import (
    CONTENT_TYPE_LATEST,
    generate_latest,
)


def metrics_view(
    _request: HttpRequest,
) -> HttpResponse:
    return HttpResponse(
        generate_latest(),
        content_type=CONTENT_TYPE_LATEST,
    )


@require_GET
def readiness_view(
    _request: HttpRequest,
) -> JsonResponse:
    try:
        with connection.cursor() as cursor:
            cursor.execute("SELECT 1")

    except DatabaseError:
        return JsonResponse(
            {"status": "unavailable"},
            status=503,
        )

    return JsonResponse(
        {"status": "ready"},
    )
