from __future__ import annotations

import copy

from app.cp.plan import build_plan_graph, validate_plan

SELECTED = {
    "CPU": "DEMO-P2",
    "MB": "DEMO-M2",
    "RAM": "DEMO-R2",
    "GPU": "DEMO-G1",
    "PSU": "DEMO-U1",
    "STORAGE": "DEMO-S1",
    "CASE": "DEMO-K1",
    "COOLER": "DEMO-H1",
}


def _plan():
    nodes, edges = build_plan_graph(SELECTED)
    return {"nodes": nodes, "edges": edges}


def test_complete_plan_structure_and_validity():
    nodes, edges = build_plan_graph(SELECTED)
    assert len(nodes) == 15
    assert len(edges) == 75
    assert [node["id"] for node in nodes] == [
        "start",
        "select-cpu",
        "select-mb",
        "select-ram",
        "select-gpu",
        "select-psu",
        "select-storage",
        "select-case",
        "select-cooler",
        "validate",
        "prepare-board",
        "prepare-case",
        "integrate",
        "verify",
        "finish",
    ]
    assert [edge["id"] for edge in edges] == [
        f"edge-{index:03d}" for index in range(1, 76)
    ]
    assert not any(
        {edge["source"], edge["target"]} == {"prepare-board", "prepare-case"}
        for edge in edges
    )
    validation = validate_plan({"nodes": nodes, "edges": edges})
    assert validation["valid"] is True
    assert validation["issues"] == []
    assert validation["open_goals"] == []
    assert validation["threats"] == []


def test_validate_plan_detects_missing_goal():
    plan = _plan()
    plan["nodes"] = [node for node in plan["nodes"] if node["id"] not in ("verify", "finish")]
    plan["edges"] = [
        edge for edge in plan["edges"] if "verify" not in (edge["source"], edge["target"])
    ]
    validation = validate_plan(plan)
    assert validation["valid"] is False
    assert validation["open_goals"] == ["VerifiedBuild"]
    assert any("VerifiedBuild" in issue for issue in validation["issues"])


def test_validate_plan_detects_cycle():
    plan = _plan()
    plan["edges"].append(
        {
            "id": "edge-999",
            "source": "finish",
            "target": "start",
            "kind": "ORDERING",
            "predicate": None,
        }
    )
    validation = validate_plan(plan)
    assert validation["valid"] is False
    assert any("cycle" in issue for issue in validation["issues"])


def test_validate_plan_detects_threat_and_repair_list():
    plan = _plan()
    plan["nodes"].append(
        {
            "id": "rogue",
            "operator": "Rogue",
            "preconditions": [],
            "add": [],
            "delete": ["boardReady"],
            "bindings": {},
            "status": "BOUND",
        }
    )
    validation = validate_plan(plan)
    assert validation["valid"] is False
    assert validation["threats"]
    assert validation["threats"][0]["status"] == "OPEN"
    assert validation["repairs"] == []


def test_validate_plan_detects_broken_references_and_predicates():
    plan = _plan()
    plan["edges"][0]["target"] = "missing-node"
    plan["edges"][1]["predicate"] = None
    plan["edges"][2]["id"] = plan["edges"][3]["id"]
    plan["nodes"][-1]["preconditions"] = ["UnknownFact"]
    validation = validate_plan(plan)
    assert validation["valid"] is False
    messages = " ".join(validation["issues"])
    assert "tidak ada" in messages
    assert "CAUSAL" in messages
    assert "berulang" in messages
    assert "UnknownFact" in messages


def test_plan_builder_is_independent_of_input_mutation():
    nodes, edges = build_plan_graph(SELECTED)
    before = copy.deepcopy((nodes, edges))
    nodes[0]["add"].append("mutated")
    edges.clear()
    rebuilt_nodes, rebuilt_edges = build_plan_graph(SELECTED)
    assert len(rebuilt_edges) == 75
    assert "mutated" not in rebuilt_nodes[0]["add"]
    assert before[0][0]["add"] != nodes[0]["add"]
