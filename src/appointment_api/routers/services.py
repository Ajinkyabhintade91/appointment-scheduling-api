"""Service catalogue. Providers manage their own; anyone may browse."""

from __future__ import annotations

from fastapi import APIRouter, HTTPException, status
from sqlalchemy import func, select

from ..deps import CurrentProvider, DbSession, PageParams
from ..models import Service
from ..schemas import Page, ServiceCreate, ServiceOut, ServiceUpdate

router = APIRouter(prefix="/services", tags=["services"])


@router.post("", response_model=ServiceOut, status_code=status.HTTP_201_CREATED)
def create_service(payload: ServiceCreate, provider: CurrentProvider, db: DbSession) -> Service:
    service = Service(provider_id=provider.id, **payload.model_dump())
    db.add(service)
    db.commit()
    db.refresh(service)
    return service


@router.get("", response_model=Page[ServiceOut])
def list_services(
    db: DbSession,
    page: PageParams,
    provider_id: int | None = None,
    is_active: bool | None = None,
) -> Page[ServiceOut]:
    filters = []
    if provider_id is not None:
        filters.append(Service.provider_id == provider_id)
    if is_active is not None:
        filters.append(Service.is_active == is_active)

    total = db.scalar(select(func.count()).select_from(Service).where(*filters)) or 0
    rows = db.scalars(
        select(Service).where(*filters).order_by(Service.id).limit(page.limit).offset(page.offset)
    ).all()

    return Page[ServiceOut](
        items=[ServiceOut.model_validate(r) for r in rows],
        total=total,
        limit=page.limit,
        offset=page.offset,
    )


@router.get("/{service_id}", response_model=ServiceOut)
def get_service(service_id: int, db: DbSession) -> Service:
    service = db.get(Service, service_id)
    if service is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="service not found")
    return service


@router.patch("/{service_id}", response_model=ServiceOut)
def update_service(
    service_id: int, payload: ServiceUpdate, provider: CurrentProvider, db: DbSession
) -> Service:
    service = db.get(Service, service_id)
    if service is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="service not found")
    if service.provider_id != provider.id:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN, detail="not your service"
        )

    for field, value in payload.model_dump(exclude_unset=True).items():
        setattr(service, field, value)
    db.commit()
    db.refresh(service)
    return service
