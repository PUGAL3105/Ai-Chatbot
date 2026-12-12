from dataclasses import dataclass
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.db.models import Role, User, UserRole


@dataclass
class AuthenticatedUser:
    id: UUID
    email: str
    full_name: str
    status: str
    roles: list[str]
    permissions: list[str]

    @property
    def is_admin(self) -> bool:
        return "admin" in self.roles

    def has_permission(self, permission: str) -> bool:
        return self.is_admin or permission in self.permissions


class UserRepository:
    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def get_by_email(self, email: str) -> User | None:
        stmt = (
            select(User)
            .where(User.email == email.lower().strip())
            .options(selectinload(User.user_roles).selectinload(UserRole.role))
        )
        result = await self.session.execute(stmt)
        return result.scalar_one_or_none()

    async def get_by_id(self, user_id: UUID) -> User | None:
        stmt = (
            select(User)
            .where(User.id == user_id)
            .options(selectinload(User.user_roles).selectinload(UserRole.role))
        )
        result = await self.session.execute(stmt)
        return result.scalar_one_or_none()

    @staticmethod
    def to_authenticated_user(user: User) -> AuthenticatedUser:
        roles = [ur.role.name for ur in user.user_roles if ur.role]
        perms: list[str] = []
        for ur in user.user_roles:
            if ur.role and isinstance(ur.role.permissions, list):
                for p in ur.role.permissions:
                    if p not in perms:
                        perms.append(p)
        return AuthenticatedUser(
            id=user.id,
            email=user.email,
            full_name=user.full_name,
            status=user.status,
            roles=roles,
            permissions=perms,
        )

    async def ensure_role(self, name: str, permissions: list[str]) -> Role:
        result = await self.session.execute(select(Role).where(Role.name == name))
        role = result.scalar_one_or_none()
        if role is None:
            role = Role(name=name, permissions=permissions)
            self.session.add(role)
            await self.session.flush()
        return role
