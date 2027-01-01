from __future__ import annotations

import secrets
import uuid
from datetime import datetime, timezone
from typing import Any, Literal
from urllib.parse import urlsplit

from fastapi import APIRouter, Depends, Header, Query
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from .config import get_settings
from .cp.engine import run_cp
from .cp.specs import CATEGORIES as SPEC_CATEGORIES, spec_errors
from .db import Build, CatalogVersion, Component, CpEvent, CpRun, get_db, utcnow
from .errors import ApiError
from .schemas import BuildRequest, ImportCatalogRequest, RunRequest

router = APIRouter(prefix="/api/v1")

CategoryFilter = Literal["CPU", "MB", "RAM", "GPU", "PSU", "STORAGE", "CASE", "COOLER"]


def iso_z(value: datetime | None) -> str | None:
    if value is None:
        return None
    if value.tzinfo is None:
        value = value.replace(tzinfo=timezone.utc)
    value = value.astimezone(timezone.utc).replace(microsecond=0)
    return value.strftime("%Y-%m-%dT%H:%M:%SZ")


def _component_dto(component: Component) -> dict[str, Any]:
    dto: dict[str, Any] = {
        "sku": component.sku,
        "category": component.category,
        "name": component.name,
        "price_idr": int(component.price_idr),
        "specs": component.specs,
        "source_url": component.source_url,
        "checked_at": iso_z(component.checked_at),
        "image_url": component.image_url,
        "synthetic": bool(component.synthetic),
    }
    if component.brand is not None:
        dto["brand"] = component.brand
    return dto


def _spec_text(specs: Any) -> str:
    if isinstance(specs, dict):
        return " ".join(_spec_text(value) for value in specs.values())
    if isinstance(specs, list):
        return " ".join(_spec_text(value) for value in specs)
    if isinstance(specs, str):
        return specs
    return ""


def _validate_url(value: str | None, *, allow_local: bool, field: str) -> list[str]:
    if value is None:
        return []
    if len(value) > 2000 or any(ord(char) < 32 for char in value):
        return [f"{field} tidak valid."]
    if allow_local and value.startswith("/") and not value.startswith("//"):
        if "\\" in value:
            return [f"{field} harus berupa path lokal atau URL http/https."]
        return []
    parts = urlsplit(value)
    if parts.scheme not in ("http", "https") or not parts.netloc or parts.username or parts.password:
        return [f"{field} harus berupa URL http/https yang valid."]
    if any(char.isspace() for char in value):
        return [f"{field} tidak boleh mengandung spasi."]
    return []


def _validate_import(payload: ImportCatalogRequest) -> list[dict[str, str]]:
    details: list[dict[str, str]] = []
    if len(payload.label) > 200:
        details.append({"field": "label", "message": "Label maksimal 200 karakter."})

    seen_skus: set[str] = set()
    categories_seen: set[str] = set()
    cpu_support_ids: set[str] = set()

    for index, component in enumerate(payload.components):
        prefix = f"components[{index}]"
        if component.sku in seen_skus:
            details.append({"field": f"{prefix}.sku", "message": "SKU duplikat dalam snapshot."})
        seen_skus.add(component.sku)
        categories_seen.add(component.category)
        if len(component.name) > 300:
            details.append({"field": f"{prefix}.name", "message": "Nama maksimal 300 karakter."})
        if len(component.sku) > 100:
            details.append({"field": f"{prefix}.sku", "message": "SKU maksimal 100 karakter."})
        if component.brand is not None and len(component.brand) > 200:
            details.append({"field": f"{prefix}.brand", "message": "Brand maksimal 200 karakter."})
        if component.synthetic != payload.synthetic:
            details.append(
                {
                    "field": f"{prefix}.synthetic",
                    "message": "Flag synthetic harus sama dengan flag snapshot.",
                }
            )
        for error in spec_errors(component.category, component.specs):
            details.append({"field": f"{prefix}.specs", "message": error})
        for error in _validate_url(
            component.source_url, allow_local=False, field=f"{prefix}.source_url"
        ):
            details.append({"field": f"{prefix}.source_url", "message": error})
        for error in _validate_url(
            component.image_url, allow_local=True, field=f"{prefix}.image_url"
        ):
            details.append({"field": f"{prefix}.image_url", "message": error})
        if component.category == "CPU" and isinstance(component.specs, dict):
            support_id = component.specs.get("cpu_support_id")
            if isinstance(support_id, str) and support_id.strip():
                if support_id in cpu_support_ids:
                    details.append(
                        {
                            "field": f"{prefix}.specs.cpu_support_id",
                            "message": "cpu_support_id duplikat dalam snapshot.",
                        }
                    )
                cpu_support_ids.add(support_id)

    missing_categories = [
        category for category in SPEC_CATEGORIES if category not in categories_seen
    ]
    if missing_categories:
        details.append(
            {
                "field": "components",
                "message": "Katalog wajib memuat kategori: " + ", ".join(missing_categories) + ".",
            }
        )

    for index, component in enumerate(payload.components):
        if component.category != "MB" or not isinstance(component.specs, dict):
            continue
        supported = component.specs.get("supported_cpu_ids")
        if isinstance(supported, list):
            for cpu_id in supported:
                if isinstance(cpu_id, str) and cpu_id not in cpu_support_ids:
                    details.append(
                        {
                            "field": f"components[{index}].specs.supported_cpu_ids",
                            "message": f"Referensi CPU {cpu_id} tidak ada pada snapshot.",
                        }
                    )
    return details


def _require_admin(authorization: str | None = Header(default=None)) -> None:
    if not authorization:
        raise ApiError(401, "UNAUTHENTICATED", "Autentikasi diperlukan.")
    parts = authorization.split(None, 1)
    if len(parts) != 2 or parts[0].lower() != "bearer" or not parts[1].strip():
        raise ApiError(401, "UNAUTHENTICATED", "Autentikasi diperlukan.")
    configured = get_settings().admin_token
    if not configured or not secrets.compare_digest(parts[1].strip(), configured):
        raise ApiError(403, "FORBIDDEN", "Akses admin diperlukan.")


@router.get("/catalog/versions")
def list_catalog_versions(session: Session = Depends(get_db)) -> dict[str, Any]:
    versions = session.scalars(
        select(CatalogVersion).order_by(CatalogVersion.created_at, CatalogVersion.version)
    ).all()
    default_version = None
    if versions:
        configured = get_settings().default_catalog_version
        available = {version.version for version in versions}
        if configured and configured in available:
            default_version = configured
        else:
            default_version = versions[0].version
    return {
        "items": [
            {
                "version": version.version,
                "label": version.label,
                "created_at": iso_z(version.created_at),
                "synthetic": bool(version.synthetic),
                "component_count": int(version.component_count),
            }
            for version in versions
        ],
        "default_version": default_version,
    }


@router.get("/components")
def list_components(
    version: str = Query(..., min_length=1),
    category: CategoryFilter | None = Query(default=None),
    q: str = Query(default="", max_length=200),
    page: int = Query(default=1, ge=1),
    limit: int = Query(default=20, ge=1, le=100),
    session: Session = Depends(get_db),
) -> dict[str, Any]:
    if session.get(CatalogVersion, version) is None:
        raise ApiError(404, "VERSION_NOT_FOUND", "Versi katalog tidak ditemukan.")

    query = select(Component).where(Component.version == version)
    if category is not None:
        query = query.where(Component.category == category)
    query = query.order_by(Component.sku.asc())
    records = session.scalars(query).all()

    term = q.strip().lower()
    if term:
        records = [
            record
            for record in records
            if term in record.sku.lower()
            or term in record.name.lower()
            or term in (record.brand or "").lower()
            or term in _spec_text(record.specs).lower()
        ]

    total = len(records)
    start = (page - 1) * limit
    page_items = records[start : start + limit]
    return {
        "version": version,
        "items": [_component_dto(item) for item in page_items],
        "page": page,
        "limit": limit,
        "total": total,
    }


@router.post("/cp/runs")
def create_cp_run(
    payload: RunRequest, session: Session = Depends(get_db)
) -> dict[str, Any]:
    catalog = session.get(CatalogVersion, payload.version)
    if catalog is None:
        raise ApiError(404, "VERSION_NOT_FOUND", "Versi katalog tidak ditemukan.")

    records = session.scalars(
        select(Component)
        .where(Component.version == payload.version)
        .order_by(Component.sku.asc())
    ).all()
    by_key: dict[tuple[str, str], Component] = {
        (record.category, record.sku): record for record in records
    }
    category_by_sku = {record.sku: record.category for record in records}

    details: list[dict[str, str]] = []
    for category in SPEC_CATEGORIES:
        if category not in payload.selections:
            continue
        sku = payload.selections[category]
        if (category, sku) not in by_key:
            if sku in category_by_sku and category_by_sku[sku] != category:
                message = f"SKU tidak berada pada kategori {category}."
            else:
                message = "SKU tidak dikenal pada versi katalog ini."
            details.append({"field": f"selections.{category}", "message": message})
    if details:
        raise ApiError(422, "VALIDATION_ERROR", "Input tidak valid.", details)

    components = [
        {
            "sku": record.sku,
            "category": record.category,
            "name": record.name,
            "brand": record.brand,
            "price_idr": int(record.price_idr),
            "specs": record.specs,
        }
        for record in records
    ]
    result, events = run_cp(
        version=payload.version,
        components=components,
        budget_idr=payload.budget_idr,
        selections=dict(payload.selections),
    )

    run_id = f"run-{uuid.uuid4().hex[:16]}"
    response: dict[str, Any] = {
        "run_id": run_id,
        "revision": payload.revision,
        "version": payload.version,
        "rules_version": result["rules_version"],
        "input": payload.model_dump(),
        "synthetic": bool(catalog.synthetic),
        "status": result["status"],
        "initial_domains": result["initial_domains"],
        "after_binding_domains": result["after_binding_domains"],
        "domains": result["domains"],
        "metrics": result["metrics"],
        "constraints": result["constraints"],
        "conflict": result["conflict"],
        "plan": result["plan"],
        "lower_bound_idr": result["lower_bound_idr"],
        "explicit_subtotal_idr": result["explicit_subtotal_idr"],
        "final_total_idr": result["final_total_idr"],
        "remaining_budget_idr": result["remaining_budget_idr"],
        "estimated_required_psu_w": result["estimated_required_psu_w"],
        "events_url": f"/api/v1/cp/runs/{run_id}/events",
        "event_count": result["event_count"],
    }

    run = CpRun(
        run_id=run_id,
        version=payload.version,
        revision=payload.revision,
        rules_version=result["rules_version"],
        input=response["input"],
        result=response,
        status=result["status"],
        created_at=utcnow(),
    )
    try:
        session.add(run)
        session.flush()
        session.add_all(
            [
                CpEvent(run_id=run_id, seq=event["seq"], event=event)
                for event in events
            ]
        )
        session.commit()
    except Exception:
        session.rollback()
        raise
    return response


@router.get("/cp/runs/{run_id}")
def get_cp_run(run_id: str, session: Session = Depends(get_db)) -> dict[str, Any]:
    run = session.get(CpRun, run_id)
    if run is None:
        raise ApiError(404, "RUN_NOT_FOUND", "Run tidak ditemukan.")
    return run.result


@router.get("/cp/runs/{run_id}/events")
def get_cp_run_events(
    run_id: str,
    offset: int = Query(default=0, ge=0),
    limit: int = Query(default=50, ge=1, le=200),
    session: Session = Depends(get_db),
) -> dict[str, Any]:
    run = session.get(CpRun, run_id)
    if run is None:
        raise ApiError(404, "RUN_NOT_FOUND", "Run tidak ditemukan.")
    total = int(
        session.scalar(
            select(func.count()).select_from(CpEvent).where(CpEvent.run_id == run_id)
        )
        or 0
    )
    events = session.scalars(
        select(CpEvent)
        .where(CpEvent.run_id == run_id)
        .order_by(CpEvent.seq.asc())
        .offset(offset)
        .limit(limit)
    ).all()
    return {
        "run_id": run_id,
        "offset": offset,
        "limit": limit,
        "total": total,
        "items": [event.event for event in events],
    }


def _build_dto(build: Build, run: CpRun) -> dict[str, Any]:
    return {
        "build_id": build.build_id,
        "name": build.name,
        "run_id": build.run_id,
        "version": run.version,
        "status": run.status,
        "created_at": iso_z(build.created_at),
    }


@router.post("/builds", status_code=201)
def create_build(
    payload: BuildRequest, session: Session = Depends(get_db)
) -> dict[str, Any]:
    run = session.get(CpRun, payload.run_id)
    if run is None:
        raise ApiError(404, "RUN_NOT_FOUND", "Run tidak ditemukan.")
    build = Build(
        build_id=f"build-{uuid.uuid4().hex[:16]}",
        name=payload.name,
        run_id=payload.run_id,
        created_at=utcnow(),
    )
    session.add(build)
    session.commit()
    return _build_dto(build, run)


@router.get("/builds/{build_id}")
def get_build(build_id: str, session: Session = Depends(get_db)) -> dict[str, Any]:
    build = session.get(Build, build_id)
    if build is None:
        raise ApiError(404, "BUILD_NOT_FOUND", "Build tidak ditemukan.")
    run = session.get(CpRun, build.run_id)
    if run is None:
        raise ApiError(404, "RUN_NOT_FOUND", "Run tidak ditemukan.")
    return _build_dto(build, run)


@router.post("/admin/catalog/import", status_code=201)
def import_catalog(
    payload: ImportCatalogRequest,
    session: Session = Depends(get_db),
    _: None = Depends(_require_admin),
) -> dict[str, Any]:
    if session.get(CatalogVersion, payload.version) is not None:
        raise ApiError(409, "VERSION_EXISTS", "Versi katalog sudah ada.")

    details = _validate_import(payload)
    if details:
        raise ApiError(422, "VALIDATION_ERROR", "Input tidak valid.", details)

    created_at = utcnow()
    catalog = CatalogVersion(
        version=payload.version,
        label=payload.label,
        created_at=created_at,
        synthetic=payload.synthetic,
        component_count=len(payload.components),
    )
    try:
        session.add(catalog)
        session.flush()
        session.add_all(
            [
                Component(
                    version=payload.version,
                    sku=component.sku,
                    category=component.category,
                    name=component.name,
                    brand=component.brand,
                    price_idr=component.price_idr,
                    specs=component.specs,
                    source_url=component.source_url,
                    checked_at=component.checked_at,
                    image_url=component.image_url,
                    synthetic=component.synthetic,
                )
                for component in payload.components
            ]
        )
        session.commit()
    except IntegrityError:
        session.rollback()
        raise ApiError(409, "VERSION_EXISTS", "Versi katalog sudah ada.")
    except Exception:
        session.rollback()
        raise

    return {
        "version": payload.version,
        "component_count": len(payload.components),
        "created_at": iso_z(created_at),
        "synthetic": payload.synthetic,
    }
