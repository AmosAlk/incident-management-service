import logging
from functools import partial
from typing import cast

from celery.contrib.django.task import DjangoTask
from django.db import transaction
from django.shortcuts import get_object_or_404
from kombu.exceptions import OperationalError
from rest_framework import generics
from rest_framework.decorators import api_view
from rest_framework.exceptions import PermissionDenied
from rest_framework.permissions import IsAuthenticated
from rest_framework.request import Request
from rest_framework.response import Response

from auditlog.models import AuditEvent
from auditlog.services import record_audit_event
from incidents.models import (
    Comment,
    Incident,
    IncidentNotificationDelivery,
)
from incidents.permissions import CanModifyIncident
from incidents.serializers import (
    CommentSerializer,
    IncidentSerializer,
    IncidentUpdateSerializer,
)
from incidents.tasks import (
    notify_administrators_incident_created,
)
from organisations.models import OrganisationMembership

logger = logging.getLogger(__name__)


def publish_incident_notification(
    delivery_id: str,
    incident_id: str,
) -> None:
    try:
        cast(
            DjangoTask,
            notify_administrators_incident_created,
        ).delay(delivery_id)

    except OperationalError as exc:
        logger.error(
            "incident_notification_publication_failed",
            extra={
                "delivery_id": delivery_id,
                "incident_id": incident_id,
                "error_type": type(exc).__name__,
            },
        )
        return

    logger.info(
        "incident_notification_scheduled",
        extra={
            "delivery_id": delivery_id,
            "incident_id": incident_id,
        },
    )


@api_view(["GET"])
def health_check(_request: Request) -> Response:
    """Report that the HTTP application is running."""
    return Response({"status": "ok"})


# Retrieve several objects OR create one.
class IncidentListCreateView(generics.ListCreateAPIView):
    # https://www.cdrf.co/3.13/rest_framework.generics/ListCreateAPIView.html
    # Internal properties of ListCreateAPIView that we are modifying.
    # permission_classes needs to specify which serializer to use.
    serializer_class = IncidentSerializer
    permission_classes = [IsAuthenticated]

    # A queryset is a django representation of a database query returning
    # model objects.
    def get_queryset(self):
        return (
            Incident.objects.filter(
                # Utilises our organisation "related name" to find its
                # memberships. Essentially traverses from each incident,
                # to its organisation, to the memberships belonging to
                # that organisation, and returns those where the correct
                # user has a membership to that organisation.
                organisation__memberships__user=self.request.user
            )
            # All fields from foreign keys are fetched in the same query,
            # rather than with additional queries afterward.
            # More efficient.
            .select_related(
                "organisation",
                "created_by",
                "assigned_to",
            )
            # Technically not needed here since we have a uniqueness constraint
            # on the user already, but if we were to query with multiple users
            # at the same time then this would be needed as the join could
            # give us the same incident several times.
            .distinct()
        )

    def perform_create(self, serializer):
        # At this point, the IncidentSerializer has already validated
        # and converted incoming data and stores it in validated_data.
        # We then extract the organisation object from that dictionary.
        organisation = serializer.validated_data["organisation"]

        membership = OrganisationMembership.objects.filter(
            organisation=organisation,
            user=self.request.user,
        ).first()

        if membership is None:
            raise PermissionDenied("You are not a member of this organisation.")

        allowed_roles = {
            OrganisationMembership.Role.ADMINISTRATOR,
            OrganisationMembership.Role.ANALYST,
        }

        if membership.role not in allowed_roles:
            raise PermissionDenied("Your role cannot create incidents.")

        # Crucial that this is carried out as an atomic transaction,
        # we cannot save into the db without successfully recording
        # the audit event.
        with transaction.atomic():
            incident = serializer.save(created_by=self.request.user)

            record_audit_event(
                organisation=incident.organisation,
                actor=self.request.user,
                action=AuditEvent.Action.INCIDENT_CREATED,
                resource_type=AuditEvent.ResourceType.INCIDENT,
                resource_id=incident.id,
            )

            delivery = IncidentNotificationDelivery.objects.create(
                incident=incident,
                kind=IncidentNotificationDelivery.Kind.CREATED,
            )

            transaction.on_commit(
                partial(
                    publish_incident_notification,
                    str(delivery.pk),
                    str(incident.pk),
                )
            )

        logger.info(
            "incident_notification_scheduled",
            extra={
                "incident_id": str(incident.pk),
                "delivery_id": str(delivery.pk),
            },
        )


# Since the retrieved UUID is called pk, DRF can automatically
# pass it to IncidentDetailView from incidents/urls.py/
class IncidentDetailView(generics.RetrieveUpdateAPIView):
    serializer_class = IncidentUpdateSerializer
    permission_classes = [
        IsAuthenticated,
        CanModifyIncident,
    ]
    http_method_names = [
        "get",
        "patch",
        "head",
        "options",
    ]

    def get_queryset(self):
        return (
            Incident.objects.filter(organisation__memberships__user=self.request.user)
            .select_related(
                "organisation",
                "created_by",
                "assigned_to",
            )
            .distinct()
        )

    def perform_update(self, serializer):
        # Needed to remove a Pylance error due to serializer
        # being Incident | None
        if serializer.instance is None:
            raise RuntimeError("Expected an existing Incident instance.")
        # Before saving to the serializer, it contains the old
        # status of the incident.
        old_status = serializer.instance.status

        with transaction.atomic():
            incident = serializer.save()

            if incident.status != old_status:
                record_audit_event(
                    organisation=incident.organisation,
                    actor=self.request.user,
                    action=AuditEvent.Action.INCIDENT_STATUS_CHANGED,
                    resource_type=AuditEvent.ResourceType.INCIDENT,
                    resource_id=incident.id,
                    metadata={
                        "old_status": old_status,
                        "new_status": incident.status,
                    },
                )


class IncidentCommentListCreateView(generics.ListCreateAPIView):
    serializer_class = CommentSerializer
    permission_classes = [IsAuthenticated]

    def get_incident(self) -> Incident:
        return get_object_or_404(
            Incident.objects.filter(
                organisation__memberships__user=self.request.user
            ).distinct(),
            # This comes from the aliases given in urls.py for incidents.
            # So we are looking for the object with the above queryset
            # and with the pk from the URL.
            pk=self.kwargs["incident_id"],
        )

    def get_queryset(self):
        incident = self.get_incident()

        return Comment.objects.filter(incident=incident).select_related(
            "author",
            "incident",
        )

    def perform_create(self, serializer):
        incident = self.get_incident()

        membership = OrganisationMembership.objects.filter(
            organisation=incident.organisation,
            user=self.request.user,
        ).first()

        allowed_roles = {
            OrganisationMembership.Role.ADMINISTRATOR,
            OrganisationMembership.Role.ANALYST,
        }

        if membership is None or membership.role not in allowed_roles:
            raise PermissionDenied("Your role cannot create comments.")

        with transaction.atomic():
            comment = serializer.save(
                incident=incident,
                author=self.request.user,
            )

            record_audit_event(
                organisation=incident.organisation,
                actor=self.request.user,
                action=AuditEvent.Action.COMMENT_CREATED,
                resource_type=AuditEvent.ResourceType.INCIDENT,
                resource_id=incident.id,
                metadata={
                    "comment_id": str(comment.id),
                },
            )
