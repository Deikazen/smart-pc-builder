"""Seed katalog demo-1 dari fixture kanonik frontend (tanpa menduplikasi data)."""

from __future__ import annotations

import json
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from .config import get_settings  # noqa: F401  (memastikan konfigurasi tervalidasi)
from .db import CatalogVersion, Component, SessionLocal, init_db


def default_fixture_path() -> Path:
    return (
        Path(__file__).resolve().parents[2]
        / "frontend"
        / "src"
        / "mocks"
        / "mock-data.json"
    )


def _parse_timestamp(value: str | None) -> datetime | None:
    if value is None:
        return None
    parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(timezone.utc)


def seed_demo_catalog(fixture_path: Path | None = None) -> bool:
    path = fixture_path or default_fixture_path()
    with path.open("r", encoding="utf-8") as handle:
        fixture: dict[str, Any] = json.load(handle)

    version_info = fixture["catalog_versions"]["items"][0]
    version = version_info["version"]
    component_items = list(fixture["components"]["items"])

    init_db()
    with SessionLocal() as session:
        existing = session.get(CatalogVersion, version)
        if existing is not None:
            return False
        session.add(
            CatalogVersion(
                version=version,
                label=version_info["label"],
                created_at=_parse_timestamp(version_info["created_at"]),
                synthetic=bool(version_info["synthetic"]),
                component_count=len(component_items),
            )
        )
        session.flush()
        session.add_all(
            [
                Component(
                    version=version,
                    sku=item["sku"],
                    category=item["category"],
                    name=item["name"],
                    brand=item.get("brand"),
                    price_idr=int(item["price_idr"]),
                    specs=item.get("specs", {}),
                    source_url=item.get("source_url"),
                    checked_at=_parse_timestamp(item.get("checked_at")),
                    image_url=item.get("image_url"),
                    synthetic=bool(item["synthetic"]),
                )
                for item in component_items
            ]
        )
        session.commit()
    return True


def main() -> None:
    path = Path(sys.argv[1]) if len(sys.argv) > 1 else None
    created = seed_demo_catalog(path)
    if created:
        print("Katalog demo-1 berhasil di-seed dari fixture frontend.")
    else:
        print("Katalog demo-1 sudah ada; seed dilewati.")


if __name__ == "__main__":
    main()
