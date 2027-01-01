"""Engine Constraint Posting: propagasi domain, konflik, plan, dan log event.

Hanya memakai propagasi constraint (arc consistency lokal untuk C01-C12 dan
pemangkasan batas bawah untuk C13). Tidak ada backtracking atau pencarian
kombinasi untuk mencari solusi.
"""

from __future__ import annotations

import copy
import time
from itertools import product
from typing import Any

from .plan import (
    GOAL,
    build_plan_graph,
    make_plan_view,
    unbound_plan,
    validate_plan,
)
from .rules import (
    CATEGORIES,
    CONFLICT_CODES,
    RULE_LABELS,
    RULE_ORDER,
    RULE_SCOPES,
    format_idr,
    required_psu_w,
    rule_holds,
    separation_reason,
)
from .specs import spec_errors

RULES_VERSION = "cp-rules-1"


def _event(
    event_type: str,
    reason: str,
    *,
    pass_no: int | None = None,
    rule_id: str | None = None,
    variable: str | None = None,
    value_sku: str | None = None,
    before_count: int | None = None,
    after_count: int | None = None,
    removed_skus: list[str] | None = None,
    snapshot: dict[str, list[str]] | None = None,
    plan_snapshot: dict[str, Any] | None = None,
) -> dict[str, Any]:
    return {
        "seq": 0,
        "event_type": event_type,
        "pass_no": pass_no,
        "rule_id": rule_id,
        "variable": variable,
        "value_sku": value_sku,
        "before_count": before_count,
        "after_count": after_count,
        "removed_skus": list(removed_skus or []),
        "snapshot": copy.deepcopy(snapshot) if snapshot is not None else None,
        "plan_snapshot": copy.deepcopy(plan_snapshot) if plan_snapshot is not None else None,
        "reason": reason,
    }


def _domain_snapshot(domains: dict[str, list[str]]) -> dict[str, list[str]]:
    return {category: list(domains[category]) for category in CATEGORIES}


def _sum_sizes(domains: dict[str, list[str]]) -> int:
    return sum(len(domains[category]) for category in CATEGORIES)


class _RunState:
    def __init__(
        self,
        version: str,
        components: list[dict[str, Any]],
        budget_idr: int,
        selections: dict[str, str],
    ) -> None:
        self.version = version
        self.budget_idr = budget_idr
        self.selections = dict(selections)

        by_category: dict[str, list[dict[str, Any]]] = {category: [] for category in CATEGORIES}
        for component in components:
            category = component["category"]
            if category in by_category:
                by_category[category].append(component)
        for category in CATEGORIES:
            by_category[category].sort(key=lambda item: item["sku"])
        self.by_category = by_category
        self.component_index: dict[tuple[str, str], dict[str, Any]] = {
            (category, component["sku"]): component
            for category in CATEGORIES
            for component in by_category[category]
        }
        self.events: list[dict[str, Any]] = []
        self.domains: dict[str, list[str]] = {
            category: [component["sku"] for component in by_category[category]]
            for category in CATEGORIES
        }
        self.iterations = 0
        self.t0 = time.perf_counter()

    # --- util domain / harga ---

    def price(self, category: str, sku: str) -> int:
        return int(self.component_index[(category, sku)]["price_idr"])

    def explicit_subtotal(self) -> int:
        return sum(
            int(self.component_index[(category, sku)]["price_idr"])
            for category, sku in self.selections.items()
            if (category, sku) in self.component_index
        )

    def lower_bound(self) -> int | None:
        if any(not self.domains[category] for category in CATEGORIES):
            return None
        return sum(
            min(self.price(category, sku) for sku in self.domains[category])
            for category in CATEGORIES
        )

    def estimated_psu_w(self) -> int | None:
        cpu_skus = self.domains["CPU"]
        gpu_skus = self.domains["GPU"]
        if len(cpu_skus) != 1 or len(gpu_skus) != 1:
            return None
        cpu = self.component_index.get(("CPU", cpu_skus[0]))
        gpu = self.component_index.get(("GPU", gpu_skus[0]))
        if not cpu or not gpu:
            return None
        cpu_power = cpu.get("specs", {}).get("power_w")
        gpu_power = gpu.get("specs", {}).get("power_w")
        if (
            not isinstance(cpu_power, int)
            or isinstance(cpu_power, bool)
            or not isinstance(gpu_power, int)
            or isinstance(gpu_power, bool)
            or cpu_power <= 0
            or gpu_power <= 0
        ):
            return None
        return required_psu_w(cpu_power, gpu_power)

    def metrics(self, after_binding: dict[str, list[str]]) -> dict[str, Any]:
        initial = _sum_sizes(
            {
                category: [component["sku"] for component in self.by_category[category]]
                for category in CATEGORIES
            }
        )
        after = _sum_sizes(after_binding)
        remaining = _sum_sizes(self.domains)
        reduction = round(100 * (after - remaining) / after, 2) if after else None
        duration_ms = round((time.perf_counter() - self.t0) * 1000, 2)
        return {
            "initial": initial,
            "after_binding": after,
            "remaining": remaining,
            "propagation_reduction_pct": reduction,
            "iterations": self.iterations,
            "duration_ms": duration_ms,
        }

    def component_values(self, scope: tuple[str, ...]) -> dict[str, dict[str, Any]] | None:
        values: dict[str, dict[str, Any]] = {}
        for category in scope:
            if len(self.domains[category]) != 1:
                return None
            component = self.component_index.get((category, self.domains[category][0]))
            if component is None:
                return None
            values[category] = component
        return values

    def constraint_results(
        self,
        *,
        data_incomplete: bool = False,
        empty_conflict: dict[str, Any] | None = None,
        budget_conflict: dict[str, Any] | None = None,
    ) -> list[dict[str, Any]]:
        results: list[dict[str, Any]] = []
        for rule_id in RULE_ORDER:
            scope = RULE_SCOPES[rule_id]
            label = RULE_LABELS[rule_id]
            state = "UNKNOWN"
            reason = f"{label}: masih ada domain jamak."

            if data_incomplete:
                reason = "Data katalog tidak lengkap; pemeriksaan dihentikan."
            elif empty_conflict is not None:
                failed_rule = empty_conflict["rule_id"]
                if rule_id == failed_rule:
                    state = "FAIL"
                    reason = empty_conflict["message"]
                elif any(not self.domains[category] for category in scope):
                    reason = "Domain kosong; aturan ini tidak disimpulkan lulus."
                else:
                    reason = f"Evaluasi dihentikan pada konflik {failed_rule}."
            elif budget_conflict is not None and rule_id == "C13":
                state = "FAIL"
                reason = budget_conflict["message"]
            elif rule_id == "C13":
                if all(len(self.domains[category]) == 1 for category in CATEGORIES):
                    total = sum(
                        self.price(category, self.domains[category][0])
                        for category in CATEGORIES
                    )
                    if total <= self.budget_idr:
                        state = "PASS"
                        reason = f"{label} sesuai pada data katalog."
                    else:
                        state = "FAIL"
                        reason = (
                            f"Total {format_idr(total)} melampaui anggaran "
                            f"{format_idr(self.budget_idr)}."
                        )
                else:
                    reason = f"{label}: total final belum terbentuk."
            else:
                values = self.component_values(scope)
                if values is not None:
                    if rule_holds(rule_id, values, self.budget_idr):
                        state = "PASS"
                        reason = f"{label} sesuai pada data katalog."
                    else:
                        state = "FAIL"
                        reason = f"{label} tidak terpenuhi."
            results.append(
                {"rule_id": rule_id, "scope": list(scope), "state": state, "reason": reason}
            )
        return results


def _apply_arc_rule(state: _RunState, rule_id: str, pass_no: int) -> dict[str, Any] | None:
    """Arc consistency satu rule. Mengembalikan conflict jika domain menjadi kosong."""
    scope = RULE_SCOPES[rule_id]
    if any(not state.domains[category] for category in scope):
        return None

    supported: dict[str, set[str]] = {category: set() for category in scope}
    for combo in product(*(state.domains[category] for category in scope)):
        values = {
            category: state.component_index[(category, sku)]
            for category, sku in zip(scope, combo)
        }
        if rule_holds(rule_id, values, state.budget_idr):
            for category, sku in zip(scope, combo):
                supported[category].add(sku)

    # Iterasi terbalik: saat seluruh kombinasi gagal, variabel belakang scope
    # dikosongkan lebih dulu (mis. C01 CPU,MB -> domain MB kosong) tanpa mengubah binding.
    for category in reversed(scope):
        unsupported = [
            sku for sku in state.domains[category] if sku not in supported[category]
        ]
        for sku in unsupported:
            before_domains = _domain_snapshot(state.domains)
            before = len(state.domains[category])
            state.domains[category] = [
                value for value in state.domains[category] if value != sku
            ]
            after = len(state.domains[category])
            reason = separation_reason(
                rule_id, category, sku, before_domains, state.component_index
            )
            state.events.append(
                _event(
                    "SEPARATION",
                    reason,
                    pass_no=pass_no,
                    rule_id=rule_id,
                    variable=category,
                    value_sku=sku,
                    before_count=before,
                    after_count=after,
                    removed_skus=[sku],
                )
            )
            if after == 0:
                return _empty_domain_conflict(state, rule_id, category, sku)
    return None


def _empty_domain_conflict(
    state: _RunState, rule_id: str, variable: str, removed_sku: str
) -> dict[str, Any]:
    scope = RULE_SCOPES[rule_id]
    conflicting: list[str] = []
    for category in CATEGORIES:
        if category in scope and category in state.selections:
            sku = state.selections[category]
            if sku not in conflicting:
                conflicting.append(sku)
    if not conflicting:
        conflicting.append(removed_sku)

    if rule_id == "C01":
        cpu_sku = state.selections.get("CPU")
        if cpu_sku is None:
            candidates = state.domains["CPU"]
            cpu_sku = candidates[0] if len(candidates) == 1 else removed_sku if variable == "CPU" else None
        mb_sku = state.selections.get("MB")
        if mb_sku is None:
            candidates = state.domains["MB"]
            mb_sku = candidates[0] if len(candidates) == 1 else removed_sku if variable == "MB" else None
        cpu = state.component_index.get(("CPU", cpu_sku)) if cpu_sku else None
        mb = state.component_index.get(("MB", mb_sku)) if mb_sku else None
        if cpu and mb:
            message = (
                f"Socket CPU {cpu['specs']['socket']} tidak kompatibel dengan "
                f"motherboard {mb['specs']['socket']}."
            )
        else:
            message = f"Konflik {rule_id}: {RULE_LABELS[rule_id]} tidak dapat dipenuhi."
    else:
        message = f"Konflik {rule_id}: {RULE_LABELS[rule_id]} tidak dapat dipenuhi."

    return {
        "code": CONFLICT_CODES[rule_id],
        "message": message,
        "rule_id": rule_id,
        "categories": list(scope),
        "conflicting_skus": conflicting,
    }


def _apply_c13_pruning(state: _RunState, pass_no: int) -> None:
    """Pangkas kandidat yang batas bawahnya (dengan kandidat itu) melebihi anggaran."""
    if any(not state.domains[category] for category in CATEGORIES):
        return
    min_price = {
        category: min(state.price(category, sku) for sku in state.domains[category])
        for category in CATEGORIES
    }
    for category in CATEGORIES:
        domain = state.domains[category]
        if not domain:
            continue
        other_min = sum(min_price[other] for other in CATEGORIES if other != category)
        bad = [
            sku
            for sku in domain
            if state.price(category, sku) + other_min > state.budget_idr
        ]
        if not bad:
            continue
        if len(bad) == len(domain):
            # Pertahankan kandidat termurah agar batas bawah global tetap dapat dilaporkan;
            # konflik anggaran akan ditetapkan oleh pemeriksaan batas bawah global.
            keep = min(domain, key=lambda sku: (state.price(category, sku), sku))
            to_remove = [sku for sku in domain if sku != keep]
        else:
            to_remove = bad
        for sku in to_remove:
            lb_with_sku = state.price(category, sku) + other_min
            before = len(state.domains[category])
            state.domains[category] = [
                value for value in state.domains[category] if value != sku
            ]
            after = len(state.domains[category])
            state.events.append(
                _event(
                    "SEPARATION",
                    f"Batas bawah dengan {sku} {format_idr(lb_with_sku)} melebihi anggaran.",
                    pass_no=pass_no,
                    rule_id="C13",
                    variable=category,
                    value_sku=sku,
                    before_count=before,
                    after_count=after,
                    removed_skus=[sku],
                )
            )

def _budget_conflict(state: _RunState, lower_bound: int) -> dict[str, Any]:
    conflicting: list[str] = []
    for category in CATEGORIES:
        if category in state.selections:
            sku = state.selections[category]
            if sku not in conflicting:
                conflicting.append(sku)
    if not conflicting:
        for category in CATEGORIES:
            if len(state.domains[category]) == 1:
                sku = state.domains[category][0]
                if sku not in conflicting:
                    conflicting.append(sku)
    return {
        "code": "BUDGET_EXCEEDED",
        "message": (
            f"Batas bawah {format_idr(lower_bound)} melampaui anggaran "
            f"{format_idr(state.budget_idr)}."
        ),
        "rule_id": "C13",
        "categories": list(CATEGORIES),
        "conflicting_skus": conflicting,
    }


def _data_incomplete(
    state: _RunState, after_binding: dict[str, list[str]], conflict: dict[str, Any]
) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    state.events.append(
        _event(
            "RESULT",
            "Status hasil: DATA_INCOMPLETE.",
            snapshot=state.domains,
        )
    )
    constraints = state.constraint_results(data_incomplete=True)
    result = {
        "version": state.version,
        "rules_version": RULES_VERSION,
        "status": "DATA_INCOMPLETE",
        "initial_domains": {
            category: [component["sku"] for component in state.by_category[category]]
            for category in CATEGORIES
        },
        "after_binding_domains": after_binding,
        "domains": _domain_snapshot(state.domains),
        "metrics": None,
        "constraints": constraints,
        "conflict": conflict,
        "plan": None,
        "lower_bound_idr": None,
        "explicit_subtotal_idr": state.explicit_subtotal(),
        "final_total_idr": None,
        "remaining_budget_idr": None,
        "estimated_required_psu_w": None,
        "event_count": len(state.events),
    }
    return result, _finalize_events(state.events)


def _finalize_events(events: list[dict[str, Any]]) -> list[dict[str, Any]]:
    for index, event in enumerate(events, start=1):
        event["seq"] = index
    return events


def _emit_plan_events(state: _RunState, nodes: list[dict[str, Any]], edges: list[dict[str, Any]]) -> None:
    added: list[dict[str, Any]] = []
    for node in nodes:
        added.append(node)
        snapshot = make_plan_view(
            copy.deepcopy(added),
            [],
            status="UNBOUND",
            complete=False,
            open_goals=[GOAL],
        )
        state.events.append(
            _event(
                "STEP_ADDITION",
                f"Operator {node['operator']} ditambahkan pada rencana.",
                plan_snapshot=snapshot,
            )
        )
    state.events.append(
        _event(
            "ESTABLISHMENT",
            "Causal link dan ordering yang tercatat diposting.",
            plan_snapshot=make_plan_view(
                copy.deepcopy(nodes),
                copy.deepcopy(edges),
                status="UNBOUND",
                complete=False,
                open_goals=[GOAL],
            ),
        )
    )


def run_cp(
    *,
    version: str,
    components: list[dict[str, Any]],
    budget_idr: int,
    selections: dict[str, str],
) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    """Jalankan CP dari snapshot awal. Mengembalikan (fields RunResponse, events)."""
    state = _RunState(version, components, budget_idr, selections)

    initial_domains = _domain_snapshot(state.domains)
    state.events.append(
        _event(
            "INIT",
            f"Snapshot awal {_sum_sizes(state.domains)} kandidat dari {version}.",
            snapshot=initial_domains,
        )
    )

    # Binding eksplisit pengguna, deterministik mengikuti urutan kategori.
    for category in CATEGORIES:
        if category not in selections:
            continue
        sku = selections[category]
        if sku not in state.domains[category]:
            raise ValueError(f"SKU {sku} tidak ada pada domain {category}.")
        before_domains = state.domains[category]
        before = len(before_domains)
        removed = [value for value in before_domains if value != sku]
        state.domains[category] = [sku]
        state.events.append(
            _event(
                "USER_BINDING",
                f"Pengguna memilih {sku}.",
                variable=category,
                value_sku=sku,
                before_count=before,
                after_count=1,
                removed_skus=removed,
            )
        )
    after_binding = _domain_snapshot(state.domains)

    # Validasi kelengkapan atribut katalog sebelum evaluasi constraint.
    missing: dict[str, list[str]] = {}
    missing_details: list[str] = []
    for category in CATEGORIES:
        if not state.domains[category]:
            missing.setdefault(category, [])
        for component in state.by_category[category]:
            errors = spec_errors(category, component.get("specs"))
            if errors:
                missing.setdefault(category, []).append(component["sku"])
                missing_details.append(f"{component['sku']}: {errors[0]}")
    if missing:
        conflict = {
            "code": "MISSING_SPEC",
            "message": (
                "Data atribut wajib katalog tidak lengkap"
                + (": " + "; ".join(missing_details[:3]) if missing_details else ".")
            ),
            "rule_id": None,
            "categories": [category for category in CATEGORIES if category in missing],
            "conflicting_skus": [
                sku
                for category in CATEGORIES
                for sku in missing.get(category, [])
            ],
        }
        return _data_incomplete(state, after_binding, conflict)

    # Posting semua constraint.
    for rule_id in RULE_ORDER:
        state.events.append(
            _event(
                "POST_CONSTRAINT",
                f"Posting {rule_id}: {RULE_LABELS[rule_id]}.",
                rule_id=rule_id,
            )
        )

    empty_conflict: dict[str, Any] | None = None
    budget_conflict: dict[str, Any] | None = None
    pass_no = 1
    while True:
        changed = False
        for rule_id in RULE_ORDER[:12]:
            before_counts = [len(state.domains[category]) for category in CATEGORIES]
            conflict = _apply_arc_rule(state, rule_id, pass_no)
            if conflict is not None:
                empty_conflict = conflict
                break
            if [len(state.domains[category]) for category in CATEGORIES] != before_counts:
                changed = True
        if empty_conflict is None:
            before_counts = [len(state.domains[category]) for category in CATEGORIES]
            _apply_c13_pruning(state, pass_no)
            if [len(state.domains[category]) for category in CATEGORIES] != before_counts:
                changed = True
            lower_bound = state.lower_bound()
            if lower_bound is not None and lower_bound > state.budget_idr:
                budget_conflict = _budget_conflict(state, lower_bound)
        state.iterations += 1

        if empty_conflict is not None or budget_conflict is not None:
            reason = (
                "Akhir pass pertama; kontradiksi terdeteksi."
                if pass_no == 1
                else f"Akhir pass {pass_no}; kontradiksi terdeteksi."
            )
            state.events.append(
                _event("PASS_END", reason, pass_no=pass_no, snapshot=state.domains)
            )
            break

        if pass_no == 1:
            reason = "Akhir pass pertama; domain diperbarui."
        elif changed:
            reason = f"Akhir pass {pass_no}; domain diperbarui."
        else:
            reason = "Pass pemeriksaan ulang: tidak ada pengurangan domain."
        state.events.append(
            _event("PASS_END", reason, pass_no=pass_no, snapshot=state.domains)
        )
        if pass_no >= 2 and not changed:
            break
        pass_no += 1

    final_domains = _domain_snapshot(state.domains)
    explicit_subtotal = state.explicit_subtotal()
    lower_bound = state.lower_bound()
    estimated_psu = state.estimated_psu_w()
    metrics = state.metrics(after_binding)

    status: str
    conflict: dict[str, Any] | None = None
    plan: dict[str, Any] | None
    final_total: int | None = None
    remaining_budget: int | None = None

    if empty_conflict is not None or budget_conflict is not None:
        status = "CONFLICT"
        conflict = empty_conflict or budget_conflict
        plan = unbound_plan()
        constraints = state.constraint_results(
            empty_conflict=empty_conflict, budget_conflict=budget_conflict
        )
        state.events.append(
            _event(
                "RESULT",
                "Status hasil: CONFLICT.",
                snapshot=final_domains,
                plan_snapshot=plan,
            )
        )
    else:
        constraints = state.constraint_results()
        complete_candidate = all(
            len(state.domains[category]) == 1 for category in CATEGORIES
        ) and all(item["state"] == "PASS" for item in constraints)

        if not complete_candidate:
            status = "PARTIAL"
            plan = unbound_plan()
            state.events.append(
                _event(
                    "RESULT",
                    "Status hasil: PARTIAL.",
                    snapshot=final_domains,
                    plan_snapshot=plan,
                )
            )
        else:
            selected = {
                category: state.domains[category][0] for category in CATEGORIES
            }
            nodes, edges = build_plan_graph(selected)
            _emit_plan_events(state, nodes, edges)
            validation = validate_plan({"nodes": nodes, "edges": edges})
            if validation["valid"]:
                status = "COMPLETE"
                plan = make_plan_view(
                    copy.deepcopy(nodes),
                    copy.deepcopy(edges),
                    status="VALID",
                    complete=True,
                    open_goals=[],
                    threats=[],
                    repairs=[],
                )
                final_total = sum(
                    state.price(category, selected[category]) for category in CATEGORIES
                )
                remaining_budget = state.budget_idr - final_total
            else:
                status = "PLAN_CONFLICT"
                plan = make_plan_view(
                    copy.deepcopy(nodes),
                    copy.deepcopy(edges),
                    status="INVALID",
                    complete=False,
                    open_goals=validation["open_goals"],
                    threats=validation["threats"],
                    repairs=validation["repairs"],
                )
                conflict = {
                    "code": "OPEN_GOAL" if validation["open_goals"] else "PLAN_INVALID",
                    "message": "Rencana gagal validasi: " + "; ".join(validation["issues"]),
                    "rule_id": None,
                    "categories": [],
                    "conflicting_skus": [],
                }
            state.events.append(
                _event(
                    "RESULT",
                    f"Status hasil: {status}.",
                    snapshot=final_domains,
                    plan_snapshot=plan,
                )
            )

    result = {
        "version": version,
        "rules_version": RULES_VERSION,
        "status": status,
        "initial_domains": initial_domains,
        "after_binding_domains": after_binding,
        "domains": final_domains,
        "metrics": metrics,
        "constraints": constraints,
        "conflict": conflict,
        "plan": plan,
        "lower_bound_idr": lower_bound,
        "explicit_subtotal_idr": explicit_subtotal,
        "final_total_idr": final_total,
        "remaining_budget_idr": remaining_budget,
        "estimated_required_psu_w": estimated_psu,
        "event_count": len(state.events),
    }
    return result, _finalize_events(state.events)
