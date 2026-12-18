from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Awaitable, Callable, Literal

from pydantic import BaseModel, Field

from app.core.exceptions import AuthorizationError, InputValidationError
from app.repositories.user_repository import AuthenticatedUser
from app.services.action_service import ALLOWED_FRONTEND_ACTIONS, ActionService
from app.services.road_rescue_service import RoadRescueService


class EmptyArgs(BaseModel):
    pass


class UpdateVehicleArgs(BaseModel):
    vehicle_id: str | None = None
    make: str | None = Field(default=None, max_length=80)
    model: str | None = Field(default=None, max_length=80)
    year: int | None = Field(default=None, ge=1960, le=2035)
    license_plate: str | None = Field(default=None, max_length=32)
    color: str | None = Field(default=None, max_length=40)
    default_location: str | None = Field(default=None, max_length=255)


class FindMechanicsArgs(BaseModel):
    location: str | None = Field(default=None, max_length=255)
    service_type: str | None = Field(default=None, max_length=80)


class CheckAvailabilityArgs(BaseModel):
    service_type: str = Field(min_length=2, max_length=80)
    location: str | None = Field(default=None, max_length=255)


class CreateBookingArgs(BaseModel):
    service_type: str = Field(min_length=2, max_length=80)
    location: str = Field(min_length=2, max_length=255)
    vehicle_id: str | None = None
    provider_id: str | None = None
    notes: str | None = Field(default=None, max_length=500)


class BookingLookupArgs(BaseModel):
    booking_code: str | None = Field(default=None, max_length=32)


class HistoryArgs(BaseModel):
    limit: int = Field(default=10, ge=1, le=25)


class CancelBookingArgs(BaseModel):
    booking_code: str = Field(min_length=2, max_length=32)
    reason: str | None = Field(default=None, max_length=300)


class SupportRequestArgs(BaseModel):
    summary: str = Field(min_length=3, max_length=500)
    category: str = Field(default="roadside", max_length=64)


class SearchChatHistoryArgs(BaseModel):
    query: str | None = Field(default=None, max_length=200)
    limit: int = Field(default=5, ge=1, le=20)


class FrontendActionArgs(BaseModel):
    action: Literal[
        "OPEN_CHAT_HISTORY",
        "OPEN_BOOKINGS",
        "OPEN_VEHICLES",
        "OPEN_PAYMENT_HISTORY",
        "OPEN_PROFILE",
        "OPEN_SETTINGS",
        "OPEN_ABOUT",
    ]
    reason: str | None = Field(default=None, max_length=200)


@dataclass
class RegisteredTool:
    name: str
    description: str
    args_schema: type[BaseModel]
    required_permission: str
    requires_confirmation: bool
    handler: Callable[[BaseModel, AuthenticatedUser, str], Awaitable[Any]]


class ToolRegistry:
    """Centralized, permission-checked, schema-validated registry of Road Rescue tools."""

    def __init__(
        self,
        rescue_service: RoadRescueService,
        action_service: ActionService | None = None,
    ) -> None:
        self.rescue = rescue_service
        self.action_service = action_service
        self._tools: dict[str, RegisteredTool] = {}
        self._register_defaults()

    def register(self, tool: RegisteredTool) -> None:
        self._tools[tool.name] = tool

    def list_tools(self) -> list[RegisteredTool]:
        return list(self._tools.values())

    def describe_tools(self) -> list[str]:
        return [
            f"{t.name}: {t.description}"
            + (" [REQUIRES_CONFIRMATION]" if t.requires_confirmation else "")
            for t in self._tools.values()
        ]

    def to_openai_tools(self) -> list[dict[str, Any]]:
        return [
            {
                "type": "function",
                "function": {
                    "name": t.name,
                    "description": t.description,
                    "parameters": t.args_schema.model_json_schema(),
                },
            }
            for t in self._tools.values()
        ]

    def get(self, name: str) -> RegisteredTool | None:
        return self._tools.get(name)

    async def execute(
        self,
        name: str,
        raw_args: dict[str, Any],
        current_user: AuthenticatedUser,
        idempotency_key: str,
    ) -> dict[str, Any]:
        tool = self._tools.get(name)
        if tool is None:
            raise InputValidationError(f"Tool '{name}' is not registered.")
        if tool.required_permission and not current_user.has_permission(
            tool.required_permission
        ):
            raise AuthorizationError(
                f"Insufficient permission ({tool.required_permission}) for tool '{name}'."
            )
        try:
            validated = tool.args_schema.model_validate(raw_args or {})
        except Exception as exc:
            raise InputValidationError(
                f"Invalid arguments for tool '{name}': {exc}"
            ) from exc

        result = await tool.handler(validated, current_user, idempotency_key)
        return {"ok": True, "tool": name, "data": result}

    def _register_defaults(self) -> None:
        async def _get_profile(_args: EmptyArgs, user: AuthenticatedUser, _idem: str):
            return await self.rescue.get_user_profile(user)

        async def _get_vehicles(_args: EmptyArgs, user: AuthenticatedUser, _idem: str):
            return await self.rescue.get_user_vehicles(user)

        async def _update_vehicle(
            args: UpdateVehicleArgs, user: AuthenticatedUser, _idem: str
        ):
            return await self.rescue.update_vehicle_details(
                user,
                vehicle_id=args.vehicle_id,
                make=args.make,
                model=args.model,
                year=args.year,
                license_plate=args.license_plate,
                color=args.color,
                default_location=args.default_location,
            )

        async def _find_mechanics(
            args: FindMechanicsArgs, _user: AuthenticatedUser, _idem: str
        ):
            return await self.rescue.find_nearby_mechanics(
                location=args.location, service_type=args.service_type
            )

        async def _check_avail(
            args: CheckAvailabilityArgs, _user: AuthenticatedUser, _idem: str
        ):
            return await self.rescue.check_service_availability(
                service_type=args.service_type, location=args.location
            )

        async def _create_booking(
            args: CreateBookingArgs, user: AuthenticatedUser, idem: str
        ):
            return await self.rescue.create_roadside_booking(
                user,
                service_type=args.service_type,
                location=args.location,
                vehicle_id=args.vehicle_id,
                provider_id=args.provider_id,
                notes=args.notes,
                idempotency_key=idem,
            )

        async def _get_booking(
            args: BookingLookupArgs, user: AuthenticatedUser, _idem: str
        ):
            return await self.rescue.get_booking_details(user, args.booking_code)

        async def _get_booking_history(
            args: HistoryArgs, user: AuthenticatedUser, _idem: str
        ):
            return await self.rescue.get_booking_history(user, args.limit)

        async def _track_booking(
            args: BookingLookupArgs, user: AuthenticatedUser, _idem: str
        ):
            return await self.rescue.track_booking(user, args.booking_code)

        async def _get_driver(
            args: BookingLookupArgs, user: AuthenticatedUser, _idem: str
        ):
            return await self.rescue.get_driver_details(user, args.booking_code)

        async def _cancel_booking(
            args: CancelBookingArgs, user: AuthenticatedUser, _idem: str
        ):
            return await self.rescue.cancel_booking(user, args.booking_code, args.reason)

        async def _get_payments(
            args: HistoryArgs, user: AuthenticatedUser, _idem: str
        ):
            return await self.rescue.get_payment_history(user, args.limit)

        async def _create_support(
            args: SupportRequestArgs, _user: AuthenticatedUser, _idem: str
        ):
            return {
                "staged": True,
                "action_type": "create_support_ticket",
                "summary": args.summary,
                "category": args.category,
            }

        async def _search_history(
            args: SearchChatHistoryArgs, user: AuthenticatedUser, _idem: str
        ):
            return await self.rescue.search_chat_history(
                user, query=args.query, limit=args.limit
            )

        async def _last_failed(_args: EmptyArgs, user: AuthenticatedUser, _idem: str):
            return await self.rescue.get_last_failed_execution(user)

        async def _frontend_action(
            args: FrontendActionArgs, _user: AuthenticatedUser, _idem: str
        ):
            if args.action not in ALLOWED_FRONTEND_ACTIONS:
                raise InputValidationError(
                    f"Unsupported frontend action '{args.action}'."
                )
            return {
                "dispatched": True,
                "frontend_action": {"action": args.action, "reason": args.reason},
            }

        specs = [
            RegisteredTool(
                "get_user_profile",
                "Get the authenticated user's profile, roles, and default location.",
                EmptyArgs,
                "chat:use",
                False,
                _get_profile,
            ),
            RegisteredTool(
                "get_user_vehicles",
                "List the authenticated user's registered vehicles.",
                EmptyArgs,
                "chat:use",
                False,
                _get_vehicles,
            ),
            RegisteredTool(
                "update_vehicle_details",
                "Stage a vehicle registration update (make, model, year, license_plate, color, default_location) for user confirmation.",
                UpdateVehicleArgs,
                "chat:use",
                True,
                _update_vehicle,
            ),
            RegisteredTool(
                "find_nearby_mechanics",
                "Find available mechanics and roadside assistance providers near a location for a service type.",
                FindMechanicsArgs,
                "chat:use",
                False,
                _find_mechanics,
            ),
            RegisteredTool(
                "check_service_availability",
                "Check live availability and fastest ETA for a roadside service type.",
                CheckAvailabilityArgs,
                "chat:use",
                False,
                _check_avail,
            ),
            RegisteredTool(
                "create_roadside_booking",
                "Create a confirmed roadside assistance booking for the authenticated user.",
                CreateBookingArgs,
                "chat:use",
                False,
                _create_booking,
            ),
            RegisteredTool(
                "get_booking_details",
                "Retrieve details of a specific booking (or the user's latest booking if booking_code is omitted).",
                BookingLookupArgs,
                "chat:use",
                False,
                _get_booking,
            ),
            RegisteredTool(
                "get_booking_history",
                "Retrieve the user's previous roadside assistance bookings.",
                HistoryArgs,
                "chat:use",
                False,
                _get_booking_history,
            ),
            RegisteredTool(
                "track_booking",
                "Track the live status, ETA, and assigned mechanic for a booking (or latest booking).",
                BookingLookupArgs,
                "chat:use",
                False,
                _track_booking,
            ),
            RegisteredTool(
                "get_driver_details",
                "Get assigned mechanic/driver name, phone, vehicle number, and ETA for a booking.",
                BookingLookupArgs,
                "chat:use",
                False,
                _get_driver,
            ),
            RegisteredTool(
                "cancel_booking",
                "Cancel an existing roadside booking. Consequential operation requiring explicit confirmation.",
                CancelBookingArgs,
                "chat:use",
                True,
                _cancel_booking,
            ),
            RegisteredTool(
                "get_payment_history",
                "Retrieve the authenticated user's payment records.",
                HistoryArgs,
                "chat:use",
                False,
                _get_payments,
            ),
            RegisteredTool(
                "create_support_request",
                "Stage a support ticket request for user confirmation.",
                SupportRequestArgs,
                "create_ticket",
                True,
                _create_support,
            ),
            RegisteredTool(
                "search_chat_history",
                "Search the authenticated user's persisted PostgreSQL chat conversations and messages by keyword.",
                SearchChatHistoryArgs,
                "chat:use",
                False,
                _search_history,
            ),
            RegisteredTool(
                "get_last_failed_execution",
                "Retrieve the user's most recent failed or unsuccessful agentic request and its error details.",
                EmptyArgs,
                "chat:use",
                False,
                _last_failed,
            ),
            RegisteredTool(
                "trigger_frontend_action",
                "Trigger a supported UI navigation action (OPEN_CHAT_HISTORY, OPEN_BOOKINGS, OPEN_VEHICLES, OPEN_PAYMENT_HISTORY, OPEN_PROFILE, OPEN_SETTINGS, OPEN_ABOUT).",
                FrontendActionArgs,
                "chat:use",
                False,
                _frontend_action,
            ),
        ]
        for tool in specs:
            self.register(tool)
