"""Seed katalog produksi (non-demo) dari struktur fixture kanonik."""

from __future__ import annotations

import copy
import json
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from .db import CatalogVersion, Component, SessionLocal, init_db
from .seed import default_fixture_path

SHOWCASE_VERSION = "2026.1"
SHOWCASE_LABEL = "Katalog Komponen PC 2026"

# Mapping SKU/identitas fixture ke katalog non-demo; spesifikasi dan harga tetap.
SHOWCASE_IDENTITY: dict[str, tuple[str, str, str]] = {
    "DEMO-P1": ("NX-CPU-A4-65", "Nexa", "Nexa Core A4 65W"),
    "DEMO-P2": ("NX-CPU-A5-65", "Nexa", "Nexa Core A5 65W"),
    "DEMO-M1": ("VX-MB-A4M", "Vortex", "Vortex B450M AM4"),
    "DEMO-M2": ("VX-MB-A5M", "Vortex", "Vortex B650M AM5"),
    "DEMO-R1": ("ST-RAM-D4-16", "Stellar", "Stellar DDR4 16GB (2x8GB)"),
    "DEMO-R2": ("ST-RAM-D5-16", "Stellar", "Stellar DDR5 16GB (2x8GB)"),
    "DEMO-G1": ("AR-GPU-V120", "Aurex", "Aurex V120 8GB"),
    "DEMO-G2": ("AR-GPU-V220", "Aurex", "Aurex V220 12GB"),
    "DEMO-U1": ("VL-PSU-450", "Voltix", "Voltix VP450 450W"),
    "DEMO-U2": ("VL-PSU-650", "Voltix", "Voltix VP650 650W"),
    "DEMO-S1": ("PR-SSD-512", "Primedrive", "Primedrive NVMe 512GB"),
    "DEMO-K1": ("AE-CASE-M1", "Aerocase", "Aerocase M1 mATX Mid Tower"),
    "DEMO-H1": ("FR-COOL-H120", "Frosttek", "Frosttek H120 Air Cooler"),
}


def build_showcase_components(fixture: dict[str, Any]) -> list[dict[str, Any]]:
    """Komponen non-demo dengan referensi CPU yang tetap konsisten."""
    sku_map = {old: identity[0] for old, identity in SHOWCASE_IDENTITY.items()}
    components: list[dict[str, Any]] = []
    for item in fixture["components"]["items"]:
        old_sku = item["sku"]
        new_sku, brand, name = SHOWCASE_IDENTITY[old_sku]
        specs = copy.deepcopy(item.get("specs", {}))
        if item["category"] == "CPU":
            specs["cpu_support_id"] = sku_map.get(
                specs["cpu_support_id"], specs["cpu_support_id"]
            )
        elif item["category"] == "MB":
            specs["supported_cpu_ids"] = [
                sku_map.get(cpu_id, cpu_id) for cpu_id in specs["supported_cpu_ids"]
            ]
            specs["bios_version"] = "F12"
        components.append(
            {
                "sku": new_sku,
                "category": item["category"],
                "name": name,
                "brand": brand,
                "price_idr": int(item["price_idr"]),
                "specs": specs,
                "source_url": item.get("source_url"),
                "checked_at": item.get("checked_at"),
                "image_url": item.get("image_url"),
                "synthetic": False,
            }
        )
    return components


def seed_showcase_catalog(fixture_path: Path | None = None) -> bool:
    path = fixture_path or default_fixture_path()
    with path.open("r", encoding="utf-8") as handle:
        fixture: dict[str, Any] = json.load(handle)

    components = build_showcase_components(fixture)
    init_db()
    with SessionLocal() as session:
        if session.get(CatalogVersion, SHOWCASE_VERSION) is not None:
            return False
        session.add(
            CatalogVersion(
                version=SHOWCASE_VERSION,
                label=SHOWCASE_LABEL,
                created_at=datetime.now(timezone.utc),
                synthetic=False,
                component_count=len(components),
            )
        )
        session.flush()
        session.add_all(
            [
                Component(
                    version=SHOWCASE_VERSION,
                    sku=item["sku"],
                    category=item["category"],
                    name=item["name"],
                    brand=item["brand"],
                    price_idr=item["price_idr"],
                    specs=item["specs"],
                    source_url=item["source_url"],
                    checked_at=item["checked_at"],
                    image_url=item["image_url"],
                    synthetic=False,
                )
                for item in components
            ]
        )
        session.commit()
    return True


def main() -> None:
    path = Path(sys.argv[1]) if len(sys.argv) > 1 else None
    created = seed_showcase_catalog(path)
    if created:
        print(f"Katalog {SHOWCASE_VERSION} berhasil di-seed.")
    else:
        print(f"Katalog {SHOWCASE_VERSION} sudah ada; seed dilewati.")


if __name__ == "__main__":
    main()
