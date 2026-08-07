"""Weekly availability rules for a provider."""

from __future__ import annotations

from fastapi import APIRouter, HTTPException, status
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError

from ..deps import CurrentProvider, DbSession
from ..models import AvailabilityRule
from ..schemas import AvailabilityCreate, AvailabilityOut

router = APIRouter(prefix="/availability", tags=["availability"])


@router.post("", response_model=AvailabilityOut, status_code=status.HTTP_201_CREATED)
def add_rule(
    payload: AvailabilityCreate, provider: CurrentProvider, db: DbSession
) -> AvailabilityRule:
    rule = AvailabilityRule(provider_id=provider.id, **payload.model_dump())
    db.add(rule)
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="an availability rule already starts at that time on that weekday",
        ) from None
    db.refresh(rule)
    return rule


@router.get("/{provider_id}", response_model=list[AvailabilityOut])
def list_rules(provider_id: int, db: DbSession) -> list[AvailabilityRule]:
    return list(
        db.scalars(
            select(AvailabilityRule)
            .where(AvailabilityRule.provider_id == provider_id)
            .order_by(AvailabilityRule.weekday, AvailabilityRule.start_time)
        ).all()
    )


@router.delete("/{rule_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_rule(rule_id: int, provider: CurrentProvider, db: DbSession) -> None:
    rule = db.get(AvailabilityRule, rule_id)
    if rule is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="rule not found")
    if rule.provider_id != provider.id:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="not your rule")
    db.delete(rule)
    db.commit()
