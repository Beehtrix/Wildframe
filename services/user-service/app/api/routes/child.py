"""User-service child account routes - creation and parent linking."""

import logging
from datetime import UTC, datetime
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.routes import (
    Principal,
    assert_body_subject_is_caller,
    get_current_principal,
    get_current_user_id,
    require_self,
)
from app.core.database import get_db_session
from app.models.child_account import ChildAccount
from app.schemas.child import ChildAccountCreate, ChildAccountResponse

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/child-accounts", tags=["child-accounts"])


@router.post("", response_model=ChildAccountResponse, status_code=status.HTTP_201_CREATED)
async def create_child_account(
    request: ChildAccountCreate,
    parent_id: Annotated[UUID, Depends(get_current_user_id)],
    db: Annotated[AsyncSession, Depends(get_db_session)],
) -> ChildAccountResponse:
    """Request a link to a child; the caller becomes the pending parent.

    The link is created pending (``confirmed_at`` is null). It counts only once the child
    (or an admin) confirms it, so nobody can attach themselves to an arbitrary user.
    """
    assert_body_subject_is_caller(request.parent_user_id, parent_id)
    if request.child_user_id == parent_id:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST, detail="A user cannot be their own child"
        )
    # Check not already linked
    stmt = select(ChildAccount).where(ChildAccount.child_user_id == request.child_user_id)
    result = await db.execute(stmt)
    if result.scalar_one_or_none():
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Child already linked")
    record = ChildAccount(
        child_user_id=request.child_user_id,
        parent_user_id=parent_id,
        relationship=request.relationship,
        verification_method=request.verification_method,
        parental_consent_verified=False,
    )
    db.add(record)
    await db.flush()
    await db.commit()
    await db.refresh(record)
    logger.info(f"Child account created: child={request.child_user_id} parent={parent_id}")
    return ChildAccountResponse.model_validate(record)


async def _get_link(db: AsyncSession, link_id: UUID) -> ChildAccount:
    result = await db.execute(select(ChildAccount).where(ChildAccount.id == link_id))
    record = result.scalar_one_or_none()
    if not record:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Child account not found")
    return record


@router.post("/{child_id}/confirm", response_model=ChildAccountResponse)
async def confirm_child_link(
    child_id: UUID,
    principal: Annotated[Principal, Depends(get_current_principal)],
    db: Annotated[AsyncSession, Depends(get_db_session)],
) -> ChildAccountResponse:
    """Activate a pending link. Only the linked child or an admin may confirm."""
    record = await _get_link(db, child_id)
    if record.child_user_id != principal.user_id and not principal.is_admin:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Only the linked child or an admin can confirm",
        )
    if record.confirmed_at is None:
        record.confirmed_at = datetime.now(UTC)
    await db.commit()
    await db.refresh(record)
    return ChildAccountResponse.model_validate(record)


@router.delete("/{child_id}", status_code=status.HTTP_204_NO_CONTENT)
async def remove_child_link(
    child_id: UUID,
    principal: Annotated[Principal, Depends(get_current_principal)],
    db: Annotated[AsyncSession, Depends(get_db_session)],
) -> None:
    """Decline or cancel a link. Child or admin any time; the requesting parent only while pending."""
    record = await _get_link(db, child_id)
    is_pending_parent = record.parent_user_id == principal.user_id and record.confirmed_at is None
    if (
        record.child_user_id != principal.user_id
        and not principal.is_admin
        and not is_pending_parent
    ):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Not authorized")
    await db.delete(record)
    await db.commit()


@router.post("/{child_id}/verify", response_model=ChildAccountResponse)
async def verify_parental_consent(
    child_id: UUID,
    principal: Annotated[Principal, Depends(get_current_principal)],
    db: Annotated[AsyncSession, Depends(get_db_session)],
) -> ChildAccountResponse:
    """Record verified parental consent. Admin-only: a parent cannot self-verify."""
    if not principal.is_admin:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN, detail="Only an admin can verify consent"
        )
    record = await _get_link(db, child_id)
    if record.confirmed_at is None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT, detail="Link is pending child confirmation"
        )
    record.parental_consent_verified = True
    record.verified_at = datetime.now(UTC)
    await db.commit()
    await db.refresh(record)
    return ChildAccountResponse.model_validate(record)


@router.get("/{user_id}", response_model=list[ChildAccountResponse])
async def list_children(
    user_id: UUID,
    _caller: Annotated[UUID, Depends(require_self)],
    db: Annotated[AsyncSession, Depends(get_db_session)],
) -> list[ChildAccountResponse]:
    """List the caller's own links (pending ones have ``confirmed_at`` null)."""
    stmt = select(ChildAccount).where(
        ChildAccount.parent_user_id == user_id, ChildAccount.is_active.is_(True)
    )
    result = await db.execute(stmt)
    records = result.scalars().all()
    return [ChildAccountResponse.model_validate(r) for r in records]
