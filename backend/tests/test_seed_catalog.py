from __future__ import annotations

from app.seed_catalog import SHOWCASE_LABEL, SHOWCASE_VERSION, seed_showcase_catalog


def test_showcase_catalog_is_non_demo_and_runnable(client):
    assert seed_showcase_catalog() is True
    assert seed_showcase_catalog() is False

    versions = client.get("/api/v1/catalog/versions").json()
    item = next(entry for entry in versions["items"] if entry["version"] == SHOWCASE_VERSION)
    assert item["label"] == SHOWCASE_LABEL
    assert item["synthetic"] is False
    assert item["component_count"] == 13

    page = client.get(
        "/api/v1/components",
        params={"version": SHOWCASE_VERSION, "limit": 100},
    ).json()
    assert page["total"] == 13
    for component in page["items"]:
        assert component["synthetic"] is False
        text = f"{component['sku']} {component['name']} {component.get('brand', '')}"
        assert "demo" not in text.lower()

    response = client.post(
        "/api/v1/cp/runs",
        json={
            "version": SHOWCASE_VERSION,
            "budget_idr": 10_000_000,
            "selections": {"CPU": "NX-CPU-A5-65", "PSU": "VL-PSU-450"},
            "revision": 1,
        },
    )
    assert response.status_code == 200
    run = response.json()
    assert run["status"] == "COMPLETE"
    assert run["synthetic"] is False
    assert run["final_total_idr"] == 9_600_000
    assert run["estimated_required_psu_w"] == 294
    assert run["plan"]["status"] == "VALID"
