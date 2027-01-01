from __future__ import annotations

import copy

ADMIN_HEADERS = {"Authorization": "Bearer test-admin-token"}


def _assert_error(response, status: int, code: str):
    assert response.status_code == status, response.text
    body = response.json()
    error = body["error"]
    assert error["code"] == code
    assert isinstance(error["message"], str) and error["message"]
    assert isinstance(error["details"], list)
    assert isinstance(error["request_id"], str) and error["request_id"]
    return error


def _import_payload(fixture_data, version="test-1"):
    return {
        "version": version,
        "label": "Dataset uji impor",
        "synthetic": True,
        "components": copy.deepcopy(fixture_data["components"]["items"]),
    }


def _run(client, budget=10_000_000, selections=None, revision=1):
    return client.post(
        "/api/v1/cp/runs",
        json={
            "version": "demo-1",
            "budget_idr": budget,
            "selections": selections or {},
            "revision": revision,
        },
    )


def test_catalog_versions_and_components(client):
    versions = client.get("/api/v1/catalog/versions")
    assert versions.status_code == 200
    body = versions.json()
    assert body["default_version"] == "demo-1"
    assert len(body["items"]) == 1
    item = body["items"][0]
    assert item["version"] == "demo-1"
    assert item["component_count"] == 13
    assert item["synthetic"] is True
    assert item["created_at"].endswith("Z")

    page = client.get("/api/v1/components", params={"version": "demo-1"})
    assert page.status_code == 200
    data = page.json()
    assert data["version"] == "demo-1"
    assert data["page"] == 1
    assert data["limit"] == 20
    assert data["total"] == 13
    assert len(data["items"]) == 13
    skus = [component["sku"] for component in data["items"]]
    assert skus == sorted(skus)

    cpu = client.get(
        "/api/v1/components", params={"version": "demo-1", "category": "CPU"}
    ).json()
    assert cpu["total"] == 2
    assert {component["sku"] for component in cpu["items"]} == {"DEMO-P1", "DEMO-P2"}

    searched = client.get(
        "/api/v1/components", params={"version": "demo-1", "q": "NVMe"}
    ).json()
    assert searched["total"] >= 2
    assert all(
        component["category"] in ("MB", "STORAGE") for component in searched["items"]
    )

    paged = client.get(
        "/api/v1/components",
        params={"version": "demo-1", "page": 2, "limit": 5},
    ).json()
    assert paged["total"] == 13
    assert len(paged["items"]) == 5
    assert paged["items"][0]["sku"] == skus[5]
    beyond = client.get(
        "/api/v1/components",
        params={"version": "demo-1", "page": 99, "limit": 5},
    ).json()
    assert beyond["items"] == []
    assert beyond["total"] == 13


def test_components_errors(client):
    _assert_error(
        client.get("/api/v1/components", params={"version": "unknown"}),
        404,
        "VERSION_NOT_FOUND",
    )
    _assert_error(client.get("/api/v1/components"), 422, "VALIDATION_ERROR")
    _assert_error(
        client.get("/api/v1/components", params={"version": "demo-1", "category": "FAN"}),
        422,
        "VALIDATION_ERROR",
    )
    _assert_error(
        client.get("/api/v1/components", params={"version": "demo-1", "page": 0}),
        422,
        "VALIDATION_ERROR",
    )
    _assert_error(
        client.get("/api/v1/components", params={"version": "demo-1", "limit": 101}),
        422,
        "VALIDATION_ERROR",
    )
    _assert_error(
        client.get("/api/v1/components", params={"version": "demo-1", "q": "x" * 201}),
        422,
        "VALIDATION_ERROR",
    )


def test_run_create_get_and_events_pagination(client):
    response = _run(client, selections={"CPU": "DEMO-P2"})
    assert response.status_code == 200
    run = response.json()
    assert run["status"] == "PARTIAL"
    assert run["revision"] == 1
    assert run["input"] == {
        "version": "demo-1",
        "budget_idr": 10_000_000,
        "selections": {"CPU": "DEMO-P2"},
        "revision": 1,
    }
    assert run["events_url"] == f"/api/v1/cp/runs/{run['run_id']}/events"
    assert run["rules_version"] == "cp-rules-1"
    assert len(run["constraints"]) == 13
    assert run["metrics"]["remaining"] == 9
    assert run["plan"]["status"] == "UNBOUND"

    fetched = client.get(f"/api/v1/cp/runs/{run['run_id']}")
    assert fetched.status_code == 200
    assert fetched.json() == run

    first = client.get(run["events_url"], params={"offset": 0, "limit": 2}).json()
    assert first["run_id"] == run["run_id"]
    assert first["offset"] == 0
    assert first["limit"] == 2
    assert first["total"] == run["event_count"]
    assert [event["seq"] for event in first["items"]] == [1, 2]

    collected = []
    offset = 0
    while offset < run["event_count"]:
        page = client.get(
            run["events_url"], params={"offset": offset, "limit": 4}
        ).json()
        assert page["total"] == run["event_count"]
        collected.extend(page["items"])
        offset += 4
    assert [event["seq"] for event in collected] == list(
        range(1, run["event_count"] + 1)
    )
    assert collected[0]["event_type"] == "INIT"
    assert collected[-1]["event_type"] == "RESULT"
    assert collected[-1]["snapshot"] == run["domains"]
    assert collected[-1]["plan_snapshot"] == run["plan"]

    _assert_error(client.get("/api/v1/cp/runs/unknown"), 404, "RUN_NOT_FOUND")
    _assert_error(
        client.get("/api/v1/cp/runs/unknown/events"), 404, "RUN_NOT_FOUND"
    )
    _assert_error(
        client.get(run["events_url"], params={"offset": -1}),
        422,
        "VALIDATION_ERROR",
    )
    _assert_error(
        client.get(run["events_url"], params={"limit": 201}),
        422,
        "VALIDATION_ERROR",
    )


def test_run_validation_errors(client):
    error = _assert_error(
        client.post(
            "/api/v1/cp/runs",
            json={
                "version": "demo-1",
                "budget_idr": 0,
                "selections": {},
                "revision": 1,
            },
        ),
        422,
        "VALIDATION_ERROR",
    )
    assert error["details"][0]["field"] == "budget_idr"
    assert "Anggaran harus berupa integer positif." in error["details"][0]["message"]

    _assert_error(
        client.post(
            "/api/v1/cp/runs",
            json={
                "version": "demo-1",
                "budget_idr": 1.5,
                "selections": {},
                "revision": 1,
            },
        ),
        422,
        "VALIDATION_ERROR",
    )
    _assert_error(
        client.post(
            "/api/v1/cp/runs",
            json={
                "version": "demo-1",
                "budget_idr": 10_000_000,
                "selections": {"CPU": "DEMO-M1"},
                "revision": 1,
            },
        ),
        422,
        "VALIDATION_ERROR",
    )
    unknown_sku = _assert_error(
        _run(client, selections={"CPU": "NOPE"}),
        422,
        "VALIDATION_ERROR",
    )
    assert unknown_sku["details"][0]["field"] == "selections.CPU"
    _assert_error(
        _run(client, selections={"FAN": "DEMO-P2"}),
        422,
        "VALIDATION_ERROR",
    )
    _assert_error(
        client.post(
            "/api/v1/cp/runs",
            json={
                "version": "unknown",
                "budget_idr": 10_000_000,
                "selections": {},
                "revision": 1,
            },
        ),
        404,
        "VERSION_NOT_FOUND",
    )
    _assert_error(
        client.post(
            "/api/v1/cp/runs",
            json={"version": "demo-1", "budget_idr": 10_000_000, "selections": {}, "revision": -1},
        ),
        422,
        "VALIDATION_ERROR",
    )
    _assert_error(
        client.post(
            "/api/v1/cp/runs",
            content='{"version":',
            headers={"content-type": "application/json"},
        ),
        400,
        "INVALID_JSON",
    )


def test_complete_run_and_conflicts_through_api(client):
    complete = _run(client, selections={"CPU": "DEMO-P2", "PSU": "DEMO-U1"}).json()
    assert complete["status"] == "COMPLETE"
    assert complete["final_total_idr"] == 9_600_000
    assert complete["remaining_budget_idr"] == 400_000
    assert complete["plan"]["status"] == "VALID"

    conflict = _run(
        client, budget=9_000_000, selections={"CPU": "DEMO-P2", "PSU": "DEMO-U1"}
    ).json()
    assert conflict["status"] == "CONFLICT"
    assert conflict["conflict"]["code"] == "BUDGET_EXCEEDED"
    assert conflict["final_total_idr"] is None

    socket = _run(client, selections={"CPU": "DEMO-P2", "MB": "DEMO-M1"}).json()
    assert socket["status"] == "CONFLICT"
    assert socket["conflict"]["code"] == "SOCKET_MISMATCH"

    reset = _run(client, selections={}).json()
    assert reset["status"] == "PARTIAL"
    assert reset["domains"] == reset["initial_domains"]

    fetched = client.get(f"/api/v1/cp/runs/{complete['run_id']}").json()
    assert fetched["input"]["selections"] == {"CPU": "DEMO-P2", "PSU": "DEMO-U1"}
    assert fetched["status"] == "COMPLETE"


def test_builds_save_and_restore(client):
    run = _run(client, selections={"CPU": "DEMO-P2", "PSU": "DEMO-U1"}).json()
    created = client.post(
        "/api/v1/builds",
        json={"run_id": run["run_id"], "name": "  Build AM5 saya  "},
    )
    assert created.status_code == 201
    build = created.json()
    assert build["name"] == "Build AM5 saya"
    assert build["run_id"] == run["run_id"]
    assert build["version"] == "demo-1"
    assert build["status"] == "COMPLETE"
    assert build["created_at"].endswith("Z")
    assert build["build_id"]

    fetched = client.get(f"/api/v1/builds/{build['build_id']}")
    assert fetched.status_code == 200
    assert fetched.json() == build

    _assert_error(
        client.post("/api/v1/builds", json={"run_id": "missing", "name": "X"}),
        404,
        "RUN_NOT_FOUND",
    )
    _assert_error(
        client.post("/api/v1/builds", json={"run_id": run["run_id"], "name": "   "}),
        422,
        "VALIDATION_ERROR",
    )
    _assert_error(client.get("/api/v1/builds/unknown"), 404, "BUILD_NOT_FOUND")


def test_admin_import_auth_and_validation(client, fixture_data):
    payload = _import_payload(fixture_data)
    _assert_error(
        client.post("/api/v1/admin/catalog/import", json=payload),
        401,
        "UNAUTHENTICATED",
    )
    _assert_error(
        client.post(
            "/api/v1/admin/catalog/import",
            json=payload,
            headers={"Authorization": "Bearer wrong"},
        ),
        403,
        "FORBIDDEN",
    )
    _assert_error(
        client.post(
            "/api/v1/admin/catalog/import",
            json=payload,
            headers={"Authorization": "Basic abc"},
        ),
        401,
        "UNAUTHENTICATED",
    )

    duplicate = client.post(
        "/api/v1/admin/catalog/import",
        json=_import_payload(fixture_data, version="demo-1"),
        headers=ADMIN_HEADERS,
    )
    _assert_error(duplicate, 409, "VERSION_EXISTS")

    # Validasi atomik: payload rusak tidak menyimpan versi baru.
    invalid_payload = _import_payload(fixture_data, version="bad-1")
    for component in invalid_payload["components"]:
        if component["category"] == "CPU":
            component["specs"].pop("socket")
            break
    _assert_error(
        client.post(
            "/api/v1/admin/catalog/import", json=invalid_payload, headers=ADMIN_HEADERS
        ),
        422,
        "VALIDATION_ERROR",
    )
    versions = client.get("/api/v1/catalog/versions").json()
    assert "bad-1" not in {item["version"] for item in versions["items"]}

    missing_category = _import_payload(fixture_data, version="bad-2")
    missing_category["components"] = [
        component
        for component in missing_category["components"]
        if component["category"] != "COOLER"
    ]
    _assert_error(
        client.post(
            "/api/v1/admin/catalog/import", json=missing_category, headers=ADMIN_HEADERS
        ),
        422,
        "VALIDATION_ERROR",
    )

    duplicate_sku = _import_payload(fixture_data, version="bad-3")
    duplicate_sku["components"].append(copy.deepcopy(duplicate_sku["components"][0]))
    _assert_error(
        client.post(
            "/api/v1/admin/catalog/import", json=duplicate_sku, headers=ADMIN_HEADERS
        ),
        422,
        "VALIDATION_ERROR",
    )

    mismatched_synthetic = _import_payload(fixture_data, version="bad-4")
    mismatched_synthetic["components"][0]["synthetic"] = False
    _assert_error(
        client.post(
            "/api/v1/admin/catalog/import",
            json=mismatched_synthetic,
            headers=ADMIN_HEADERS,
        ),
        422,
        "VALIDATION_ERROR",
    )

    bad_url = _import_payload(fixture_data, version="bad-5")
    bad_url["components"][0]["source_url"] = "javascript:alert(1)"
    _assert_error(
        client.post(
            "/api/v1/admin/catalog/import", json=bad_url, headers=ADMIN_HEADERS
        ),
        422,
        "VALIDATION_ERROR",
    )

    bad_reference = _import_payload(fixture_data, version="bad-6")
    for component in bad_reference["components"]:
        if component["category"] == "MB":
            component["specs"]["supported_cpu_ids"].append("NOPE")
            break
    _assert_error(
        client.post(
            "/api/v1/admin/catalog/import", json=bad_reference, headers=ADMIN_HEADERS
        ),
        422,
        "VALIDATION_ERROR",
    )

    valid = _import_payload(fixture_data, version="test-1")
    valid["components"][0]["brand"] = None
    imported = client.post(
        "/api/v1/admin/catalog/import", json=valid, headers=ADMIN_HEADERS
    )
    assert imported.status_code == 201, imported.text
    body = imported.json()
    assert body["version"] == "test-1"
    assert body["component_count"] == 13
    assert body["synthetic"] is True
    assert body["created_at"].endswith("Z")

    versions = client.get("/api/v1/catalog/versions").json()
    assert versions["default_version"] == "demo-1"
    assert {item["version"] for item in versions["items"]} == {"demo-1", "test-1"}

    imported_components = client.get(
        "/api/v1/components", params={"version": "test-1"}
    ).json()
    assert imported_components["total"] == 13
    first = imported_components["items"][0]
    assert "brand" not in first

    run_imported = client.post(
        "/api/v1/cp/runs",
        json={
            "version": "test-1",
            "budget_idr": 10_000_000,
            "selections": {"CPU": "DEMO-P2", "PSU": "DEMO-U1"},
            "revision": 3,
        },
    )
    assert run_imported.status_code == 200
    assert run_imported.json()["status"] == "COMPLETE"
    assert run_imported.json()["revision"] == 3
