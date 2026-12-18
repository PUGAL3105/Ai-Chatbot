from datetime import datetime, timezone
from typing import Any
from uuid import UUID

from app.core.exceptions import AuthorizationError, InputValidationError, NotFoundError
from app.repositories.audit_repository import AuditRepository
from app.repositories.conversation_repository import ConversationRepository
from app.repositories.user_repository import AuthenticatedUser
from app.schemas.chat import ActionConfirmResponse, NavigationAction, PendingAction

ALLOWED_NAVIGATION_ROUTES: dict[str, str] = {
    "dashboard": "Open Dashboard",
    "my_requests": "Open My Requests",
    "reports": "Open Reports",
    "help_center": "Open Help Center",
    "settings": "Open Settings",
}

SUPPORTED_ACTIONS: dict[str, dict[str, str]] = {
    "create_support_ticket": {
        "permission": "create_ticket",
        "title": "Create support ticket",
    },
    "cancel_roadside_booking": {
        "permission": "chat:use",
        "title": "Cancel roadside booking",
    },
    "update_vehicle_details": {
        "permission": "chat:use",
        "title": "Update vehicle details",
    },
}

ALLOWED_FRONTEND_ACTIONS: set[str] = {
    "OPEN_CHAT_HISTORY",
    "OPEN_BOOKINGS",
    "OPEN_VEHICLES",
    "OPEN_PAYMENT_HISTORY",
    "OPEN_PROFILE",
    "OPEN_SETTINGS",
    "OPEN_ABOUT",
}


class ActionService:
    """Validates allow-listed route navigation and manages confirmation-gated actions."""

    def __init__(
        self,
        convo_repo: ConversationRepository,
        audit_repo: AuditRepository,
    ) -> None:
        self.convo_repo = convo_repo
        self.audit_repo = audit_repo

    @staticmethod
    def validate_navigation(route_key: str | None) -> NavigationAction | None:
        if not route_key:
            return None
        key = route_key.strip().lower()
        if key not in ALLOWED_NAVIGATION_ROUTES:
            return None
        return NavigationAction(route_key=key, label=ALLOWED_NAVIGATION_ROUTES[key])

    @staticmethod
    def get_allowed_routes() -> list[NavigationAction]:
        return [
            NavigationAction(route_key=k, label=v)
            for k, v in ALLOWED_NAVIGATION_ROUTES.items()
        ]

    async def stage_proposed_action(
        self,
        proposed_action: dict[str, Any] | None,
        conversation_id: UUID,
        message_id: UUID,
        current_user: AuthenticatedUser,
    ) -> PendingAction | None:
        if not proposed_action:
            return None

        action_type = str(proposed_action.get("action_type", "")).strip()
        spec = SUPPORTED_ACTIONS.get(action_type)
        if not spec:
            return None

        if not current_user.has_permission(spec["permission"]):
            await self.audit_repo.record(
                event_type="action_proposal_denied",
                resource_type="action",
                outcome="denied",
                user_id=current_user.id,
                metadata={"action_type": action_type},
            )
            return None

        summary = str(proposed_action.get("summary", "")).strip()[:500]
        if not summary:
            summary = "Assistance requested from chat assistant"
        category = str(proposed_action.get("category", "general")).strip()[:64] or "general"

        payload: dict[str, Any] = {"summary": summary, "category": category}
        if action_type == "cancel_roadside_booking":
            payload["booking_code"] = str(proposed_action.get("booking_code", "")).strip()
            payload["reason"] = str(proposed_action.get("reason", "")).strip()[:300]
        elif action_type == "update_vehicle_details":
            for field in (
                "vehicle_id",
                "make",
                "model",
                "year",
                "license_plate",
                "color",
                "default_location",
            ):
                if proposed_action.get(field) is not None:
                    payload[field] = proposed_action[field]
        record = await self.convo_repo.create_action_record(
            conversation_id=conversation_id,
            message_id=message_id,
            user_id=current_user.id,
            action_type=action_type,
            title=spec["title"],
            summary=summary,
            payload=payload,
        )
        await self.audit_repo.record(
            event_type="action_proposed",
            resource_type="action",
            resource_id=str(record.id),
            outcome="pending",
            user_id=current_user.id,
            metadata={"action_type": action_type},
        )
        return PendingAction(
            action_id=record.id,
            action_type=record.action_type,
            title=record.title,
            summary=record.summary,
            payload=record.payload,
            status="pending",
        )

    async def confirm_action(
        self,
        action_id: UUID,
        confirm: bool,
        current_user: AuthenticatedUser,
    ) -> ActionConfirmResponse:
        record = await self.convo_repo.get_action_record(action_id)
        if record is None:
            raise NotFoundError("Action proposal not found.")

        if record.user_id != current_user.id and not current_user.is_admin:
            raise AuthorizationError("You are not authorized to confirm this action.")

        if record.status != "pending":
            raise InputValidationError(
                f"This action has already been {record.status}."
            )

        spec = SUPPORTED_ACTIONS.get(record.action_type)
        if not spec or not current_user.has_permission(spec["permission"]):
            raise AuthorizationError("Insufficient permissions for this action.")

        now = datetime.now(timezone.utc)
        record.confirmed_at = now

        if not confirm:
            record.status = "cancelled"
            record.result = {"cancelled_by": str(current_user.id)}
            await self.audit_repo.record(
                event_type="action_cancelled",
                resource_type="action",
                resource_id=str(record.id),
                outcome="cancelled",
                user_id=current_user.id,
                metadata={"action_type": record.action_type},
            )
            from app.services.redis_memory import RedisAgentMemory

            await RedisAgentMemory().clear_pending_action(
                str(current_user.id), str(record.conversation_id)
            )
            return ActionConfirmResponse(
                success=True,
                action_id=record.id,
                status="cancelled",
                message="Action was cancelled. No changes were made.",
                result=record.result,
            )

        # Execute validated application action through backend service
        if record.action_type == "cancel_roadside_booking":
            from app.services.road_rescue_service import RoadRescueService

            rescue = RoadRescueService(self.convo_repo.session, self.audit_repo)
            booking_code = str(record.payload.get("booking_code", "")).strip()
            reason = record.payload.get("reason")
            cancelled = await rescue.cancel_booking(
                current_user, booking_code=booking_code, reason=reason
            )
            record.status = "executed"
            record.result = cancelled
            await self.audit_repo.record(
                event_type="action_executed",
                resource_type="action",
                resource_id=str(record.id),
                outcome="executed",
                user_id=current_user.id,
                metadata={
                    "action_type": record.action_type,
                    "booking_code": booking_code,
                },
            )
            from app.services.redis_memory import RedisAgentMemory

            await RedisAgentMemory().clear_pending_action(
                str(current_user.id), str(record.conversation_id)
            )
            return ActionConfirmResponse(
                success=True,
                action_id=record.id,
                status="executed",
                message=f"Booking #{cancelled['booking_code']} has been cancelled.",
                result=cancelled,
            )

        if record.action_type == "update_vehicle_details":
            from app.services.road_rescue_service import RoadRescueService

            rescue = RoadRescueService(self.convo_repo.session, self.audit_repo)
            updated_vehicle = await rescue.update_vehicle_details(
                current_user,
                vehicle_id=record.payload.get("vehicle_id"),
                make=record.payload.get("make"),
                model=record.payload.get("model"),
                year=record.payload.get("year"),
                license_plate=record.payload.get("license_plate"),
                color=record.payload.get("color"),
                default_location=record.payload.get("default_location"),
            )
            record.status = "executed"
            record.result = updated_vehicle
            await self.audit_repo.record(
                event_type="action_executed",
                resource_type="action",
                resource_id=str(record.id),
                outcome="executed",
                user_id=current_user.id,
                metadata={
                    "action_type": record.action_type,
                    "vehicle_id": updated_vehicle.get("vehicle_id"),
                },
            )
            from app.services.redis_memory import RedisAgentMemory

            await RedisAgentMemory().clear_pending_action(
                str(current_user.id), str(record.conversation_id)
            )
            return ActionConfirmResponse(
                success=True,
                action_id=record.id,
                status="executed",
                message=f"Vehicle {updated_vehicle.get('make', '')} {updated_vehicle.get('model', '')} updated successfully.".strip(),
                result=updated_vehicle,
            )

        ticket_ref = f"SUP-{str(record.id)[:8].upper()}"
        record.status = "executed"
        record.result = {
            "ticket_id": ticket_ref,
            "summary": record.payload.get("summary", record.summary),
            "category": record.payload.get("category", "general"),
            "status": "open",
        }
        await self.audit_repo.record(
            event_type="action_executed",
            resource_type="action",
            resource_id=str(record.id),
            outcome="executed",
            user_id=current_user.id,
            metadata={"action_type": record.action_type, "ticket_id": ticket_ref},
        )
        from app.services.redis_memory import RedisAgentMemory

        await RedisAgentMemory().clear_pending_action(
            str(current_user.id), str(record.conversation_id)
        )
        return ActionConfirmResponse(
            success=True,
            action_id=record.id,
            status="executed",
            message=f"Support ticket {ticket_ref} created successfully.",
            result=record.result,
        )
