from __future__ import annotations

import uuid
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.core.exceptions import AuthorizationError, InputValidationError, NotFoundError
from app.db.models import (
    AgentExecutionRecord,
    Conversation,
    Message,
    PaymentRecord,
    RoadsideBooking,
    ServiceProvider,
    User,
    Vehicle,
)
from app.repositories.audit_repository import AuditRepository
from app.repositories.user_repository import AuthenticatedUser


class RoadRescueService:
    """Authorized domain operations for Road Rescue vehicles, providers, bookings, and payments."""

    def __init__(self, session: AsyncSession, audit_repo: AuditRepository) -> None:
        self.session = session
        self.audit_repo = audit_repo

    async def get_user_profile(self, current_user: AuthenticatedUser) -> dict[str, Any]:
        res = await self.session.execute(select(User).where(User.id == current_user.id))
        user = res.scalar_one_or_none()
        if user is None:
            raise NotFoundError("User profile not found.")
        vehicles = await self.get_user_vehicles(current_user)
        default_loc = next(
            (v["default_location"] for v in vehicles if v.get("default_location")), None
        )
        return {
            "user_id": str(user.id),
            "full_name": user.full_name,
            "email": user.email,
            "roles": current_user.roles,
            "default_location": default_loc,
            "vehicle_count": len(vehicles),
        }

    async def get_user_vehicles(
        self, current_user: AuthenticatedUser
    ) -> list[dict[str, Any]]:
        res = await self.session.execute(
            select(Vehicle)
            .where(Vehicle.user_id == current_user.id)
            .order_by(Vehicle.updated_at.desc())
        )
        return [
            {
                "vehicle_id": str(v.id),
                "make": v.make,
                "model": v.model,
                "year": v.year,
                "license_plate": v.license_plate,
                "color": v.color,
                "fuel_type": v.fuel_type,
                "default_location": v.default_location,
            }
            for v in res.scalars().all()
        ]

    async def update_vehicle_details(
        self,
        current_user: AuthenticatedUser,
        vehicle_id: str | None = None,
        make: str | None = None,
        model: str | None = None,
        year: int | None = None,
        license_plate: str | None = None,
        color: str | None = None,
        default_location: str | None = None,
    ) -> dict[str, Any]:
        stmt = select(Vehicle).where(Vehicle.user_id == current_user.id)
        if vehicle_id:
            try:
                vid = uuid.UUID(vehicle_id)
            except ValueError as exc:
                raise InputValidationError("Invalid vehicle_id format.") from exc
            stmt = stmt.where(Vehicle.id == vid)
        res = await self.session.execute(stmt.order_by(Vehicle.updated_at.desc()).limit(1))
        vehicle = res.scalar_one_or_none()

        if vehicle is None:
            if not (make and model and license_plate):
                raise NotFoundError(
                    "No existing vehicle found. Provide make, model, and license_plate to register one."
                )
            vehicle = Vehicle(
                user_id=current_user.id,
                make=make.strip()[:80],
                model=model.strip()[:80],
                year=year or 2024,
                license_plate=license_plate.strip()[:32],
                color=color.strip()[:40] if color else None,
                default_location=default_location.strip()[:255] if default_location else None,
            )
            self.session.add(vehicle)
        else:
            if make:
                vehicle.make = make.strip()[:80]
            if model:
                vehicle.model = model.strip()[:80]
            if year is not None:
                vehicle.year = year
            if license_plate:
                vehicle.license_plate = license_plate.strip()[:32]
            if color is not None:
                vehicle.color = color.strip()[:40]
            if default_location is not None:
                vehicle.default_location = default_location.strip()[:255]

        await self.session.flush()
        await self.audit_repo.record(
            event_type="vehicle_updated",
            resource_type="vehicle",
            resource_id=str(vehicle.id),
            outcome="success",
            user_id=current_user.id,
        )
        return {
            "vehicle_id": str(vehicle.id),
            "make": vehicle.make,
            "model": vehicle.model,
            "year": vehicle.year,
            "license_plate": vehicle.license_plate,
            "color": vehicle.color,
            "default_location": vehicle.default_location,
        }

    async def find_nearby_mechanics(
        self,
        location: str | None = None,
        service_type: str | None = None,
    ) -> list[dict[str, Any]]:
        res = await self.session.execute(
            select(ServiceProvider).where(ServiceProvider.is_available.is_(True))
        )
        providers = list(res.scalars().all())
        loc_q = (location or "").strip().lower()
        svc_q = (service_type or "").strip().lower()

        scored: list[tuple[int, ServiceProvider]] = []
        for p in providers:
            score = 0
            if loc_q and p.city_area.lower() in loc_q or loc_q in p.city_area.lower():
                score += 2
            specs = [s.lower() for s in (p.specialty_services or [])]
            if svc_q and any(svc_q in s or s in svc_q for s in specs):
                score += 2
            scored.append((score, p))

        scored.sort(key=lambda item: (-item[0], item[1].eta_minutes))
        return [
            {
                "provider_id": str(p.id),
                "name": p.name,
                "city_area": p.city_area,
                "specialty_services": p.specialty_services,
                "eta_minutes": p.eta_minutes,
                "rating": p.rating,
                "is_available": p.is_available,
            }
            for _, p in scored[:5]
        ]

    async def check_service_availability(
        self, service_type: str, location: str | None = None
    ) -> dict[str, Any]:
        matches = await self.find_nearby_mechanics(
            location=location, service_type=service_type
        )
        return {
            "service_type": service_type,
            "location": location or "All covered metro & highway zones",
            "available": len(matches) > 0,
            "available_providers": len(matches),
            "fastest_eta_minutes": matches[0]["eta_minutes"] if matches else None,
            "providers": matches[:3],
        }

    @staticmethod
    def _serialize_booking(b: RoadsideBooking) -> dict[str, Any]:
        return {
            "booking_id": str(b.id),
            "booking_code": b.booking_code,
            "service_type": b.service_type,
            "location": b.location_text,
            "status": b.status,
            "eta_minutes": b.eta_minutes,
            "eta_text": f"{b.eta_minutes} min" if b.eta_minutes else None,
            "notes": b.notes,
            "vehicle": (
                f"{b.vehicle.year} {b.vehicle.make} {b.vehicle.model} ({b.vehicle.license_plate})"
                if b.vehicle
                else None
            ),
            "driver": (
                {
                    "name": b.provider.name,
                    "phone": b.provider.phone,
                    "vehicle_number": b.provider.vehicle_number,
                    "rating": b.provider.rating,
                }
                if b.provider
                else None
            ),
            "created_at": b.created_at.isoformat(),
        }

    async def create_roadside_booking(
        self,
        current_user: AuthenticatedUser,
        service_type: str,
        location: str,
        vehicle_id: str | None = None,
        provider_id: str | None = None,
        notes: str | None = None,
        idempotency_key: str | None = None,
    ) -> dict[str, Any]:
        if idempotency_key:
            existing_res = await self.session.execute(
                select(RoadsideBooking)
                .options(selectinload(RoadsideBooking.vehicle), selectinload(RoadsideBooking.provider))
                .where(
                    RoadsideBooking.idempotency_key == idempotency_key,
                    RoadsideBooking.user_id == current_user.id,
                )
            )
            existing = existing_res.scalar_one_or_none()
            if existing is not None:
                data = self._serialize_booking(existing)
                data["idempotent_replay"] = True
                return data

        resolved_vehicle: Vehicle | None = None
        v_stmt = select(Vehicle).where(Vehicle.user_id == current_user.id)
        if vehicle_id:
            v_stmt = v_stmt.where(Vehicle.id == uuid.UUID(vehicle_id))
        resolved_vehicle = (
            await self.session.execute(v_stmt.order_by(Vehicle.updated_at.desc()).limit(1))
        ).scalar_one_or_none()

        resolved_provider: ServiceProvider | None = None
        if provider_id:
            resolved_provider = (
                await self.session.execute(
                    select(ServiceProvider).where(
                        ServiceProvider.id == uuid.UUID(provider_id),
                        ServiceProvider.is_available.is_(True),
                    )
                )
            ).scalar_one_or_none()
        if resolved_provider is None:
            candidates = await self.find_nearby_mechanics(
                location=location, service_type=service_type
            )
            if candidates:
                resolved_provider = (
                    await self.session.execute(
                        select(ServiceProvider).where(
                            ServiceProvider.id == uuid.UUID(candidates[0]["provider_id"])
                        )
                    )
                ).scalar_one_or_none()

        code = f"RR-{uuid.uuid4().hex[:6].upper()}"
        booking = RoadsideBooking(
            booking_code=code,
            user_id=current_user.id,
            vehicle_id=resolved_vehicle.id if resolved_vehicle else None,
            provider_id=resolved_provider.id if resolved_provider else None,
            service_type=service_type.strip()[:80],
            location_text=location.strip()[:255],
            status="in_progress" if resolved_provider else "pending",
            eta_minutes=resolved_provider.eta_minutes if resolved_provider else 25,
            notes=notes.strip()[:500] if notes else None,
            idempotency_key=idempotency_key,
        )
        self.session.add(booking)
        await self.session.flush()
        await self.session.refresh(booking, attribute_names=["vehicle", "provider"])

        await self.audit_repo.record(
            event_type="roadside_booking_created",
            resource_type="booking",
            resource_id=booking.booking_code,
            outcome="success",
            user_id=current_user.id,
            metadata={"service_type": booking.service_type, "status": booking.status},
        )
        return self._serialize_booking(booking)

    async def _get_owned_booking(
        self, current_user: AuthenticatedUser, booking_ref: str | None = None
    ) -> RoadsideBooking:
        stmt = (
            select(RoadsideBooking)
            .options(selectinload(RoadsideBooking.vehicle), selectinload(RoadsideBooking.provider))
            .where(RoadsideBooking.user_id == current_user.id)
        )
        if booking_ref:
            ref = booking_ref.strip().lstrip("#")
            try:
                bid = uuid.UUID(ref)
                stmt = stmt.where(RoadsideBooking.id == bid)
            except ValueError:
                stmt = stmt.where(RoadsideBooking.booking_code == ref.upper())
        else:
            stmt = stmt.order_by(RoadsideBooking.created_at.desc()).limit(1)

        booking = (await self.session.execute(stmt)).scalar_one_or_none()
        if booking is None:
            # Check if booking exists for another user to enforce explicit AuthorizationError vs NotFoundError
            if booking_ref:
                ref = booking_ref.strip().lstrip("#").upper()
                other = (
                    await self.session.execute(
                        select(RoadsideBooking.id).where(RoadsideBooking.booking_code == ref)
                    )
                ).scalar_one_or_none()
                if other is not None and not current_user.is_admin:
                    raise AuthorizationError("You are not authorized to access this booking.")
            raise NotFoundError("No matching roadside booking found for your account.")
        return booking

    async def get_booking_details(
        self, current_user: AuthenticatedUser, booking_code: str | None = None
    ) -> dict[str, Any]:
        booking = await self._get_owned_booking(current_user, booking_code)
        return self._serialize_booking(booking)

    async def get_booking_history(
        self, current_user: AuthenticatedUser, limit: int = 10
    ) -> list[dict[str, Any]]:
        res = await self.session.execute(
            select(RoadsideBooking)
            .options(selectinload(RoadsideBooking.vehicle), selectinload(RoadsideBooking.provider))
            .where(RoadsideBooking.user_id == current_user.id)
            .order_by(RoadsideBooking.created_at.desc())
            .limit(min(max(1, limit), 25))
        )
        return [self._serialize_booking(b) for b in res.scalars().all()]

    async def track_booking(
        self, current_user: AuthenticatedUser, booking_code: str | None = None
    ) -> dict[str, Any]:
        booking = await self._get_owned_booking(current_user, booking_code)
        data = self._serialize_booking(booking)
        data["tracking_stage"] = (
            "Driver En Route"
            if booking.status == "in_progress"
            else booking.status.replace("_", " ").title()
        )
        return data

    async def get_driver_details(
        self, current_user: AuthenticatedUser, booking_code: str | None = None
    ) -> dict[str, Any]:
        booking = await self._get_owned_booking(current_user, booking_code)
        if not booking.provider:
            return {
                "booking_code": booking.booking_code,
                "assigned": False,
                "message": "No driver has been assigned yet.",
            }
        return {
            "booking_code": booking.booking_code,
            "assigned": True,
            "driver_name": booking.provider.name,
            "phone": booking.provider.phone,
            "vehicle_number": booking.provider.vehicle_number,
            "rating": booking.provider.rating,
            "eta_minutes": booking.eta_minutes,
        }

    async def cancel_booking(
        self, current_user: AuthenticatedUser, booking_code: str, reason: str | None = None
    ) -> dict[str, Any]:
        booking = await self._get_owned_booking(current_user, booking_code)
        if booking.status in {"completed", "cancelled"}:
            raise InputValidationError(
                f"Booking #{booking.booking_code} is already {booking.status}."
            )
        booking.status = "cancelled"
        if reason:
            booking.notes = f"Cancelled: {reason.strip()[:300]}"
        await self.session.flush()
        await self.audit_repo.record(
            event_type="roadside_booking_cancelled",
            resource_type="booking",
            resource_id=booking.booking_code,
            outcome="success",
            user_id=current_user.id,
        )
        return self._serialize_booking(booking)

    async def get_payment_history(
        self, current_user: AuthenticatedUser, limit: int = 10
    ) -> list[dict[str, Any]]:
        res = await self.session.execute(
            select(PaymentRecord, RoadsideBooking.booking_code)
            .join(RoadsideBooking, PaymentRecord.booking_id == RoadsideBooking.id)
            .where(PaymentRecord.user_id == current_user.id)
            .order_by(PaymentRecord.created_at.desc())
            .limit(min(max(1, limit), 25))
        )
        return [
            {
                "payment_id": str(p.id),
                "booking_code": code,
                "amount": f"${p.amount_cents / 100:.2f}",
                "currency": p.currency,
                "status": p.status,
                "method": f"•••• {p.method_last4}",
                "created_at": p.created_at.isoformat(),
            }
            for p, code in res.all()
        ]

    async def search_chat_history(
        self,
        current_user: AuthenticatedUser,
        query: str | None = None,
        limit: int = 5,
    ) -> list[dict[str, Any]]:
        """Search durable PostgreSQL conversations & messages owned by current_user."""
        safe_limit = min(max(1, limit), 20)
        stmt = (
            select(Conversation)
            .where(Conversation.user_id == current_user.id)
            .order_by(Conversation.updated_at.desc())
        )
        convos = (await self.session.execute(stmt)).scalars().all()
        q = (query or "").strip().lower()
        results: list[dict[str, Any]] = []
        for convo in convos:
            msg_stmt = (
                select(Message)
                .where(Message.conversation_id == convo.id)
                .order_by(Message.created_at.asc())
            )
            msgs = (await self.session.execute(msg_stmt)).scalars().all()
            title = convo.title or "Untitled conversation"
            matched_snippets = [
                f"{m.role}: {m.content[:180]}"
                for m in msgs
                if not q or q in m.content.lower() or q in title.lower()
            ]
            if q and not matched_snippets:
                continue
            results.append(
                {
                    "conversation_id": str(convo.id),
                    "title": title,
                    "message_count": len(msgs),
                    "updated_at": convo.updated_at.isoformat(),
                    "snippets": matched_snippets[-3:]
                    if matched_snippets
                    else [f"{m.role}: {m.content[:180]}" for m in msgs[-2:]],
                }
            )
            if len(results) >= safe_limit:
                break
        return results

    async def get_last_failed_execution(
        self, current_user: AuthenticatedUser
    ) -> dict[str, Any]:
        """Return the most recent failed agent execution record for current_user."""
        stmt = (
            select(AgentExecutionRecord)
            .where(
                AgentExecutionRecord.user_id == current_user.id,
                AgentExecutionRecord.status == "failed",
            )
            .order_by(AgentExecutionRecord.created_at.desc())
            .limit(1)
        )
        rec = (await self.session.execute(stmt)).scalar_one_or_none()
        if rec is None:
            return {"found": False, "message": "No failed requests found on your account."}
        return {
            "found": True,
            "execution_id": str(rec.id),
            "session_id": rec.session_id,
            "command_text": rec.command_text,
            "status": rec.status,
            "error_message": rec.error_message,
            "steps": rec.steps,
            "created_at": rec.created_at.isoformat(),
        }
