from __future__ import annotations

import copy

from app.cp.engine import run_cp


def _run(components, selections, budget=10_000_000, version="demo-1"):
    return run_cp(
        version=version,
        components=copy.deepcopy(components),
        budget_idr=budget,
        selections=selections,
    )


def _same_domains(left, right):
    if set(left) != set(right):
        return False
    return all(
        len(left[key]) == len(right[key])
        and set(left[key]) == set(right[key])
        for key in left
    )


def _assert_plan_drawable(plan):
    node_ids = [node["id"] for node in plan["nodes"]]
    edge_ids = [edge["id"] for edge in plan["edges"]]
    assert len(node_ids) == len(set(node_ids))
    assert len(edge_ids) == len(set(edge_ids))
    for edge in plan["edges"]:
        assert edge["source"] in node_ids
        assert edge["target"] in node_ids
        assert (edge["kind"] == "CAUSAL") == (edge["predicate"] is not None)


def assert_trace_consistent(result, events):
    assert [event["seq"] for event in events] == list(range(1, len(events) + 1))
    assert result["event_count"] == len(events)
    assert events[0]["event_type"] == "INIT"
    assert events[0]["snapshot"] == result["initial_domains"]
    assert [index for index, event in enumerate(events) if event["event_type"] == "RESULT"] == [
        len(events) - 1
    ]

    domains = {key: list(value) for key, value in events[0]["snapshot"].items()}
    plan = None
    for event in events[1:]:
        variable = event["variable"]
        removed = event["removed_skus"]
        if variable:
            before = domains[variable]
            if event["value_sku"] is not None:
                assert event["value_sku"] in result["initial_domains"][variable]
            assert all(sku in before for sku in removed)
            after = [sku for sku in before if sku not in removed]
            counted = bool(removed) or event["before_count"] is not None or event["after_count"] is not None
            if counted:
                assert event["before_count"] == len(before)
                assert event["after_count"] == len(after)
            if removed:
                domains[variable] = after
        else:
            assert not removed
        if event["snapshot"] is not None:
            assert _same_domains(event["snapshot"], domains)
        if event["plan_snapshot"] is not None:
            _assert_plan_drawable(event["plan_snapshot"])
            plan = event["plan_snapshot"]

    if result["domains"] is not None:
        assert _same_domains(domains, result["domains"])
    if result["plan"] is not None:
        if plan is not None:
            assert plan == result["plan"]
        _assert_plan_drawable(result["plan"])


def test_empty_selection_is_partial(components):
    result, events = _run(components, {})
    assert result["status"] == "PARTIAL"
    assert result["metrics"]["initial"] == 13
    assert result["metrics"]["after_binding"] == 13
    assert result["metrics"]["remaining"] == 13
    assert result["metrics"]["propagation_reduction_pct"] == 0
    assert result["lower_bound_idr"] == 7_300_000
    assert result["explicit_subtotal_idr"] == 0
    assert result["final_total_idr"] is None
    assert result["remaining_budget_idr"] is None
    assert result["estimated_required_psu_w"] is None
    assert result["plan"]["status"] == "UNBOUND"
    states = {item["rule_id"]: item["state"] for item in result["constraints"]}
    assert states["C09"] == "PASS"
    assert all(state == "UNKNOWN" for rule, state in states.items() if rule != "C09")
    assert_trace_consistent(result, events)


def test_partial_cpu_p2_reduces_domains(components):
    result, events = _run(components, {"CPU": "DEMO-P2"})
    assert result["status"] == "PARTIAL"
    assert result["metrics"]["initial"] == 13
    assert result["metrics"]["after_binding"] == 12
    assert result["metrics"]["remaining"] == 9
    assert result["metrics"]["propagation_reduction_pct"] == 25
    assert result["domains"]["MB"] == ["DEMO-M2"]
    assert result["domains"]["RAM"] == ["DEMO-R2"]
    assert result["domains"]["GPU"] == ["DEMO-G1"]
    assert result["domains"]["PSU"] == ["DEMO-U1", "DEMO-U2"]
    assert result["lower_bound_idr"] == 9_600_000
    assert result["explicit_subtotal_idr"] == 2_400_000
    assert result["estimated_required_psu_w"] == 294
    states = {item["rule_id"]: item["state"] for item in result["constraints"]}
    for rule_id in [f"C{index:02d}" for index in range(1, 10)]:
        assert states[rule_id] == "PASS"
    for rule_id in ("C10", "C11", "C12", "C13"):
        assert states[rule_id] == "UNKNOWN"
    assert result["plan"]["status"] == "UNBOUND"
    assert result["final_total_idr"] is None
    assert any(event["event_type"] == "SEPARATION" for event in events)
    assert_trace_consistent(result, events)


def test_complete_cpu_psu_build(components):
    result, events = _run(components, {"CPU": "DEMO-P2", "PSU": "DEMO-U1"})
    assert result["status"] == "COMPLETE"
    assert result["metrics"]["initial"] == 13
    assert result["metrics"]["after_binding"] == 11
    assert result["metrics"]["remaining"] == 8
    assert result["metrics"]["propagation_reduction_pct"] == 27.27
    assert result["final_total_idr"] == 9_600_000
    assert result["remaining_budget_idr"] == 400_000
    assert result["estimated_required_psu_w"] == 294
    assert result["lower_bound_idr"] == 9_600_000
    assert result["explicit_subtotal_idr"] == 3_000_000
    assert result["conflict"] is None
    assert all(item["state"] == "PASS" for item in result["constraints"])
    assert len(result["constraints"]) == 13
    plan = result["plan"]
    assert plan["status"] == "VALID"
    assert plan["complete"] is True
    assert len(plan["nodes"]) == 15
    assert len(plan["edges"]) == 75
    assert plan["open_goals"] == []
    assert plan["threats"] == []
    assert plan["repairs"] == []
    step_events = [event for event in events if event["event_type"] == "STEP_ADDITION"]
    assert len(step_events) == 15
    assert sum(event["event_type"] == "ESTABLISHMENT" for event in events) == 1
    assert result["event_count"] == 38
    assert_trace_consistent(result, events)


def test_complete_with_psu_u2(components):
    result, events = _run(components, {"CPU": "DEMO-P2", "PSU": "DEMO-U2"})
    assert result["status"] == "COMPLETE"
    assert result["final_total_idr"] == 9_900_000
    assert result["remaining_budget_idr"] == 100_000
    assert result["estimated_required_psu_w"] == 294
    assert result["plan"]["status"] == "VALID"
    assert_trace_consistent(result, events)


def test_budget_conflict_keeps_input(components):
    result, events = _run(components, {"CPU": "DEMO-P2", "PSU": "DEMO-U1"}, budget=9_000_000)
    assert result["status"] == "CONFLICT"
    assert result["conflict"]["code"] == "BUDGET_EXCEEDED"
    assert result["conflict"]["rule_id"] == "C13"
    assert result["conflict"]["categories"] == [
        "CPU",
        "MB",
        "RAM",
        "GPU",
        "PSU",
        "STORAGE",
        "CASE",
        "COOLER",
    ]
    assert result["conflict"]["conflicting_skus"] == ["DEMO-P2", "DEMO-U1"]
    assert result["lower_bound_idr"] == 9_600_000
    assert result["explicit_subtotal_idr"] == 3_000_000
    assert result["final_total_idr"] is None
    assert result["remaining_budget_idr"] is None
    assert result["plan"]["status"] == "UNBOUND"
    states = {item["rule_id"]: item["state"] for item in result["constraints"]}
    assert all(states[f"C{index:02d}"] == "PASS" for index in range(1, 13))
    assert states["C13"] == "FAIL"
    assert_trace_consistent(result, events)


def test_socket_conflict_does_not_replace_user_selection(components):
    result, events = _run(components, {"CPU": "DEMO-P2", "MB": "DEMO-M1"})
    assert result["status"] == "CONFLICT"
    assert result["conflict"]["code"] == "SOCKET_MISMATCH"
    assert result["conflict"]["rule_id"] == "C01"
    assert result["conflict"]["categories"] == ["CPU", "MB"]
    assert result["conflict"]["conflicting_skus"] == ["DEMO-P2", "DEMO-M1"]
    assert result["domains"]["MB"] == []
    assert result["lower_bound_idr"] is None
    assert result["explicit_subtotal_idr"] == 3_500_000
    states = {item["rule_id"]: item["state"] for item in result["constraints"]}
    assert states["C01"] == "FAIL"
    assert all(state != "PASS" for state in states.values())
    assert result["plan"]["status"] == "UNBOUND"
    assert_trace_consistent(result, events)


def test_data_incomplete_when_spec_missing(components):
    broken = copy.deepcopy(components)
    for component in broken:
        if component["sku"] == "DEMO-M2":
            component["specs"].pop("supported_cpu_ids")
    result, events = _run(broken, {"CPU": "DEMO-P2"})
    assert result["status"] == "DATA_INCOMPLETE"
    assert result["conflict"]["code"] == "MISSING_SPEC"
    assert result["conflict"]["categories"] == ["MB"]
    assert result["conflict"]["conflicting_skus"] == ["DEMO-M2"]
    assert result["metrics"] is None
    assert result["plan"] is None
    assert result["lower_bound_idr"] is None
    assert result["explicit_subtotal_idr"] == 2_400_000
    assert len(result["constraints"]) == 13
    assert all(item["state"] == "UNKNOWN" for item in result["constraints"])
    assert len(events) == 3
    assert [event["event_type"] for event in events] == ["INIT", "USER_BINDING", "RESULT"]
    assert_trace_consistent(result, events)


def test_plan_conflict_is_reported(components, monkeypatch):
    monkeypatch.setattr(
        "app.cp.engine.build_plan_graph", lambda _selected: ([], [])
    )
    result, events = _run(components, {"CPU": "DEMO-P2", "PSU": "DEMO-U1"})
    assert result["status"] == "PLAN_CONFLICT"
    assert result["conflict"]["code"] == "OPEN_GOAL"
    assert result["plan"]["status"] == "INVALID"
    assert result["plan"]["complete"] is False
    assert result["plan"]["open_goals"] == ["VerifiedBuild"]
    assert result["final_total_idr"] is None
    assert result["remaining_budget_idr"] is None
    assert_trace_consistent(result, events)
