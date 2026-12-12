import asyncio
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from resolveos.auth.passwords import hash_password
from resolveos.core.errors import Failure
from resolveos.domain.enums import Role
from resolveos.domain.schemas import Assignment, NewUser, OrganizationInput
from resolveos.persistence.models import Membership, Organization, User


async def provision(db: AsyncSession, assignment: Assignment, new_user: NewUser | None) -> None:
    org = await db.get(Organization, assignment.organization_id)
    if not org or not org.is_active:
        raise Failure(404, "active_organization_required")
    user = await db.scalar(select(User).where(User.email == assignment.email))
    if new_user:
        if user or new_user.email != assignment.email:
            raise Failure(409, "email_conflict")
        digest = await asyncio.to_thread(hash_password, new_user.password.get_secret_value())
        user = User(email=new_user.email, full_name=new_user.full_name, password_hash=digest)
        db.add(user)
        await db.flush()
    if not user or not user.is_active:
        raise Failure(404, "active_user_required")
    if await db.get(Membership, (org.id, user.id)):
        raise Failure(409, "membership_exists")
    db.add(Membership(organization_id=org.id, user_id=user.id, role=assignment.role))
    await db.flush()


async def bootstrap(db: AsyncSession, data: OrganizationInput, admin: NewUser) -> UUID:
    org = Organization(**data.model_dump())
    db.add(org)
    await db.flush()
    await provision(
        db, Assignment(email=admin.email, organization_id=org.id, role=Role.ADMIN), admin
    )
    return org.id
