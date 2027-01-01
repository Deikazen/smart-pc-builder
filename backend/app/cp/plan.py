"""Pembentukan dan validasi PAD (plan graph) sesuai docs/api-contract.md §11."""

from __future__ import annotations

from typing import Any

from .rules import CATEGORIES, RULE_ORDER, SYMBOLS

CATEGORY_SLUG = {
    "CPU": "cpu",
    "MB": "mb",
    "RAM": "ram",
    "GPU": "gpu",
    "PSU": "psu",
    "STORAGE": "storage",
    "CASE": "case",
    "COOLER": "cooler",
}

CATEGORY_NODE = {category: f"select-{CATEGORY_SLUG[category]}" for category in CATEGORIES}

GOAL = "VerifiedBuild"


def _node(
    node_id: str,
    operator: str,
    preconditions: list[str],
    add: list[str],
    delete: list[str],
    bindings: dict[str, str],
    status: str = "BOUND",
) -> dict[str, Any]:
    return {
        "id": node_id,
        "operator": operator,
        "preconditions": preconditions,
        "add": add,
        "delete": delete,
        "bindings": bindings,
        "status": status,
    }


def build_plan_nodes(selected: dict[str, str]) -> list[dict[str, Any]]:
    nodes: list[dict[str, Any]] = []

    start_add = [f"unbound({category})" for category in CATEGORIES]
    start_add += [f"member({category},{selected[category]})" for category in CATEGORIES]
    start_add += [
        "needsValidation",
        "boardPending",
        "casePending",
        "integrationPending",
        "verificationPending",
    ]
    start_add += [f"constraint_pass({rule_id})" for rule_id in RULE_ORDER]
    nodes.append(_node("start", "START", [], start_add, [], {}))

    for category in CATEGORIES:
        sku = selected[category]
        preconditions = [f"member({category},{sku})", f"unbound({category})"]
        nodes.append(
            _node(
                CATEGORY_NODE[category],
                f"Select({SYMBOLS[category]})",
                preconditions,
                [f"bound({category},{sku})"],
                [f"unbound({category})"],
                {category: sku},
            )
        )

    nodes.append(
        _node(
            "validate",
            "ValidateBuild",
            [f"bound({category},{selected[category]})" for category in CATEGORIES]
            + [f"constraint_pass({rule_id})" for rule_id in RULE_ORDER],
            ["compatible", "withinBudget"],
            ["needsValidation"],
            {category: selected[category] for category in CATEGORIES},
        )
    )

    board_categories = ("CPU", "MB", "RAM", "STORAGE", "COOLER")
    nodes.append(
        _node(
            "prepare-board",
            "PrepareBoard",
            ["compatible"] + [f"bound({category},{selected[category]})" for category in board_categories],
            ["boardReady"],
            ["boardPending"],
            {category: selected[category] for category in board_categories},
        )
    )

    case_categories = ("CASE", "PSU")
    nodes.append(
        _node(
            "prepare-case",
            "PrepareCase",
            ["compatible"] + [f"bound({category},{selected[category]})" for category in case_categories],
            ["caseReady"],
            ["casePending"],
            {category: selected[category] for category in case_categories},
        )
    )

    nodes.append(
        _node(
            "integrate",
            "Integrate",
            ["boardReady", "caseReady", f"bound(GPU,{selected['GPU']})"],
            ["integrated"],
            ["integrationPending"],
            {"GPU": selected["GPU"]},
        )
    )
    nodes.append(
        _node(
            "verify",
            "VerifyPlan",
            ["integrated", "compatible", "withinBudget"],
            [GOAL],
            ["verificationPending"],
            {},
        )
    )
    nodes.append(
        _node("finish", "FINISH", [GOAL], [], [], {})
    )
    return nodes


def build_plan_edges(selected: dict[str, str]) -> list[dict[str, Any]]:
    edges: list[dict[str, Any]] = []

    def add(source: str, target: str, kind: str, predicate: str | None = None) -> None:
        edges.append(
            {
                "id": f"edge-{len(edges) + 1:03d}",
                "source": source,
                "target": target,
                "kind": kind,
                "predicate": predicate,
            }
        )

    for category in CATEGORIES:
        node_id = CATEGORY_NODE[category]
        sku = selected[category]
        add("start", node_id, "ORDERING")
        add("start", node_id, "CAUSAL", f"member({category},{sku})")
        add("start", node_id, "CAUSAL", f"unbound({category})")
        add(node_id, "validate", "ORDERING")
        add(node_id, "validate", "CAUSAL", f"bound({category},{sku})")

    for rule_id in RULE_ORDER:
        add("start", "validate", "CAUSAL", f"constraint_pass({rule_id})")

    add("validate", "prepare-board", "ORDERING")
    add("validate", "prepare-board", "CAUSAL", "compatible")
    add("validate", "prepare-case", "ORDERING")
    add("validate", "prepare-case", "CAUSAL", "compatible")

    for category in ("CPU", "MB", "RAM", "STORAGE", "COOLER"):
        add(
            CATEGORY_NODE[category],
            "prepare-board",
            "CAUSAL",
            f"bound({category},{selected[category]})",
        )
    for category in ("CASE", "PSU"):
        add(
            CATEGORY_NODE[category],
            "prepare-case",
            "CAUSAL",
            f"bound({category},{selected[category]})",
        )

    add("prepare-board", "integrate", "ORDERING")
    add("prepare-board", "integrate", "CAUSAL", "boardReady")
    add("prepare-case", "integrate", "ORDERING")
    add("prepare-case", "integrate", "CAUSAL", "caseReady")
    add(CATEGORY_NODE["GPU"], "integrate", "CAUSAL", f"bound(GPU,{selected['GPU']})")
    add("integrate", "verify", "ORDERING")
    add("integrate", "verify", "CAUSAL", "integrated")
    add("validate", "verify", "CAUSAL", "compatible")
    add("validate", "verify", "CAUSAL", "withinBudget")
    add("verify", "finish", "ORDERING")
    add("verify", "finish", "CAUSAL", GOAL)
    return edges


def build_plan_graph(selected: dict[str, str]) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    return build_plan_nodes(selected), build_plan_edges(selected)


def unbound_plan() -> dict[str, Any]:
    return {
        "status": "UNBOUND",
        "complete": False,
        "nodes": [],
        "edges": [],
        "open_goals": [GOAL],
        "threats": [],
        "repairs": [],
    }


def make_plan_view(
    nodes: list[dict[str, Any]],
    edges: list[dict[str, Any]],
    *,
    status: str,
    complete: bool,
    open_goals: list[str] | None = None,
    threats: list[dict[str, Any]] | None = None,
    repairs: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    return {
        "status": status,
        "complete": complete,
        "nodes": nodes,
        "edges": edges,
        "open_goals": list(open_goals or []),
        "threats": list(threats or []),
        "repairs": list(repairs or []),
    }


def _reachable(adjacency: dict[str, list[str]], start: str) -> set[str]:
    seen: set[str] = set()
    stack = [start]
    while stack:
        current = stack.pop()
        for nxt in adjacency.get(current, []):
            if nxt not in seen:
                seen.add(nxt)
                stack.append(nxt)
    return seen


def validate_plan(plan: dict[str, Any]) -> dict[str, Any]:
    """Validasi referensi, acyclicity, causal link, precondition, goal, dan ancaman."""
    issues: list[str] = []
    nodes = plan.get("nodes", [])
    edges = plan.get("edges", [])

    node_by_id: dict[str, dict[str, Any]] = {}
    for node in nodes:
        node_id = node.get("id")
        if not isinstance(node_id, str) or not node_id:
            issues.append("Node plan tanpa ID.")
            continue
        if node_id in node_by_id:
            issues.append(f"ID node plan berulang: {node_id}.")
        node_by_id[node_id] = node

    edge_ids: set[str] = set()
    valid_edges: list[dict[str, Any]] = []
    for edge in edges:
        edge_id = edge.get("id")
        if not isinstance(edge_id, str) or not edge_id:
            issues.append("Edge plan tanpa ID.")
            continue
        if edge_id in edge_ids:
            issues.append(f"ID edge plan berulang: {edge_id}.")
        edge_ids.add(edge_id)
        source = edge.get("source")
        target = edge.get("target")
        if source not in node_by_id or target not in node_by_id:
            issues.append(f"Edge {edge_id} merujuk node yang tidak ada.")
            continue
        kind = edge.get("kind")
        predicate = edge.get("predicate")
        if kind == "ORDERING" and predicate is not None:
            issues.append(f"Edge ORDERING {edge_id} tidak boleh memiliki predicate.")
        elif kind == "CAUSAL" and (not isinstance(predicate, str) or not predicate):
            issues.append(f"Edge CAUSAL {edge_id} wajib memiliki predicate.")
        elif kind not in ("ORDERING", "CAUSAL"):
            issues.append(f"Jenis edge {edge_id} tidak dikenal.")
        else:
            valid_edges.append(edge)

    adjacency: dict[str, list[str]] = {node_id: [] for node_id in node_by_id}
    for edge in valid_edges:
        adjacency[edge["source"]].append(edge["target"])

    # Cycle detection (semua edge ordering + causal).
    state: dict[str, int] = {}

    def visit(node_id: str) -> bool:
        current = state.get(node_id, 0)
        if current == 1:
            return True
        if current == 2:
            return False
        state[node_id] = 1
        if any(visit(nxt) for nxt in adjacency.get(node_id, [])):
            return True
        state[node_id] = 2
        return False

    for node_id in node_by_id:
        if visit(node_id):
            issues.append("Plan graph mengandung cycle.")
            break

    # Causal support untuk setiap precondition.
    causal_by_target: dict[str, dict[str, list[dict[str, Any]]]] = {}
    for edge in valid_edges:
        if edge["kind"] == "CAUSAL":
            causal_by_target.setdefault(edge["target"], {}).setdefault(
                edge["predicate"], []
            ).append(edge)

    for node in nodes:
        node_id = node.get("id")
        if node_id not in node_by_id:
            continue
        for precondition in node.get("preconditions", []):
            supporting = [
                edge
                for edge in causal_by_target.get(node_id, {}).get(precondition, [])
                if precondition in node_by_id.get(edge["source"], {}).get("add", [])
            ]
            if not supporting:
                issues.append(
                    f"Precondition {precondition} pada {node_id} tidak memiliki causal link yang ditopang."
                )

    # Ancaman: node lain yang menghapus predicate causal link dan dapat berada di antaranya.
    threats: list[dict[str, Any]] = []
    reach_cache: dict[str, set[str]] = {}

    def reach(node_id: str) -> set[str]:
        if node_id not in reach_cache:
            reach_cache[node_id] = _reachable(adjacency, node_id)
        return reach_cache[node_id]

    for edge in valid_edges:
        if edge["kind"] != "CAUSAL":
            continue
        predicate = edge["predicate"]
        source = edge["source"]
        target = edge["target"]
        for node in nodes:
            node_id = node.get("id")
            if node_id in (source, target) or node_id not in node_by_id:
                continue
            if predicate not in node.get("delete", []):
                continue
            forced_before_source = source in reach(node_id)
            forced_after_target = node_id in reach(target)
            if forced_before_source or forced_after_target:
                continue
            threats.append(
                {
                    "id": f"threat-{len(threats) + 1:03d}",
                    "node_id": node_id,
                    "causal_edge_id": edge["id"],
                    "predicate": predicate,
                    "status": "OPEN",
                    "reason": (
                        f"Node {node_id} menghapus {predicate} yang dibutuhkan causal link {edge['id']}."
                    ),
                }
            )

    if threats:
        issues.append("Plan memiliki ancaman causal link yang belum terselesaikan.")

    goal_added = any(GOAL in node.get("add", []) for node in nodes)
    open_goals = [] if goal_added else [GOAL]
    if not goal_added:
        issues.append(f"Goal {GOAL} belum dicapai oleh operator mana pun.")

    return {
        "valid": not issues,
        "issues": issues,
        "open_goals": open_goals,
        "threats": threats,
        "repairs": [],
    }
