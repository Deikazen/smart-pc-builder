from __future__ import annotations

import copy

from app.cp.rules import format_idr, required_psu_w, rule_holds
from app.cp.specs import spec_errors


def _component(components, category, sku):
    return next(
        component
        for component in components
        if component["category"] == category and component["sku"] == sku
    )


def _values(components, **selection):
    return {
        category: copy.deepcopy(_component(components, category, sku))
        for category, sku in selection.items()
    }


BASE = {
    "CPU": "DEMO-P2",
    "MB": "DEMO-M2",
    "RAM": "DEMO-R2",
    "GPU": "DEMO-G1",
    "PSU": "DEMO-U1",
    "STORAGE": "DEMO-S1",
    "CASE": "DEMO-K1",
    "COOLER": "DEMO-H1",
}


def _base(components):
    return _values(components, **BASE)


def test_c01_socket(components):
    assert rule_holds("C01", _base(components), 10_000_000)
    values = _values(components, **{**BASE, "MB": "DEMO-M1", "RAM": "DEMO-R1"})
    assert not rule_holds("C01", values, 10_000_000)


def test_c02_cpu_support_and_bios(components):
    assert rule_holds("C02", _base(components), 10_000_000)
    values = _base(components)
    values["MB"]["specs"]["supported_cpu_ids"] = ["DEMO-P1"]
    assert not rule_holds("C02", values, 10_000_000)
    values = _base(components)
    values["MB"]["specs"]["bios_version"] = " "
    assert not rule_holds("C02", values, 10_000_000)


def test_c03_ram_type(components):
    assert rule_holds("C03", _base(components), 10_000_000)
    values = _values(components, **{**BASE, "RAM": "DEMO-R1"})
    assert not rule_holds("C03", values, 10_000_000)


def test_c04_ram_capacity_and_slots(components):
    assert rule_holds("C04", _base(components), 10_000_000)
    values = _base(components)
    values["RAM"]["specs"]["module_count"] = 5
    assert not rule_holds("C04", values, 10_000_000)
    values = _base(components)
    values["RAM"]["specs"]["capacity_gb"] = 256
    assert not rule_holds("C04", values, 10_000_000)
    values = _base(components)
    values["RAM"]["specs"].update({"capacity_gb": 64, "module_count": 1})
    values["MB"]["specs"]["max_ram_per_module_gb"] = 32
    assert not rule_holds("C04", values, 10_000_000)


def test_c05_storage_support(components):
    assert rule_holds("C05", _base(components), 10_000_000)
    values = _base(components)
    values["STORAGE"]["specs"]["interface"] = "SATA"
    assert not rule_holds("C05", values, 10_000_000)


def test_c06_mb_form_factor(components):
    assert rule_holds("C06", _base(components), 10_000_000)
    values = _base(components)
    values["CASE"]["specs"]["supported_mb_form_factors"] = ["ATX"]
    assert not rule_holds("C06", values, 10_000_000)


def test_c07_gpu_clearance_boundary(components):
    assert rule_holds("C07", _base(components), 10_000_000)
    values = _base(components)
    values["GPU"]["specs"]["length_mm"] = 330
    assert rule_holds("C07", values, 10_000_000)
    values["GPU"]["specs"]["length_mm"] = 331
    assert not rule_holds("C07", values, 10_000_000)


def test_c08_cooler_socket_and_capacity(components):
    assert rule_holds("C08", _base(components), 10_000_000)
    values = _base(components)
    values["COOLER"]["specs"]["supported_sockets"] = ["AM4"]
    assert not rule_holds("C08", values, 10_000_000)
    values = _base(components)
    values["COOLER"]["specs"]["cooling_capacity_w"] = 64
    assert not rule_holds("C08", values, 10_000_000)
    values["COOLER"]["specs"]["cooling_capacity_w"] = 65
    assert rule_holds("C08", values, 10_000_000)


def test_c09_cooler_clearance_boundary(components):
    assert rule_holds("C09", _base(components), 10_000_000)
    values = _base(components)
    values["COOLER"]["specs"]["height_mm"] = 165
    assert rule_holds("C09", values, 10_000_000)
    values["COOLER"]["specs"]["height_mm"] = 166
    assert not rule_holds("C09", values, 10_000_000)


def test_c10_psu_form_factor(components):
    assert rule_holds("C10", _base(components), 10_000_000)
    values = _base(components)
    values["PSU"]["specs"]["form_factor"] = "SFX"
    assert not rule_holds("C10", values, 10_000_000)


def test_c11_psu_wattage_boundary(components):
    assert required_psu_w(65, 120) == 294
    assert required_psu_w(65, 220) == 419
    assert rule_holds("C11", _base(components), 10_000_000)
    values = _base(components)
    values["PSU"]["specs"]["wattage_w"] = 293
    assert not rule_holds("C11", values, 10_000_000)
    values["PSU"]["specs"]["wattage_w"] = 294
    assert rule_holds("C11", values, 10_000_000)


def test_c12_psu_connectors(components):
    assert rule_holds("C12", _base(components), 10_000_000)
    values = _base(components)
    values["GPU"]["specs"]["required_connectors"]["PCIe8"] = 2
    values["PSU"]["specs"]["connectors"]["PCIe8"] = 1
    assert not rule_holds("C12", values, 10_000_000)
    values = _base(components)
    del values["PSU"]["specs"]["connectors"]["EPS8"]
    assert not rule_holds("C12", values, 10_000_000)


def test_c13_budget_boundary(components):
    values = _base(components)
    total = sum(component["price_idr"] for component in values.values())
    assert rule_holds("C13", values, total)
    assert not rule_holds("C13", values, total - 1)


def test_spec_validation_and_formatting(components):
    for component in components:
        assert spec_errors(component["category"], component["specs"]) == []
    cpu = copy.deepcopy(_component(components, "CPU", "DEMO-P2"))
    del cpu["specs"]["socket"]
    assert spec_errors("CPU", cpu["specs"])
    cpu["specs"]["power_w"] = True
    assert spec_errors("CPU", cpu["specs"])
    mb = copy.deepcopy(_component(components, "MB", "DEMO-M2"))
    mb["specs"]["storage_support"] = []
    assert spec_errors("MB", mb["specs"])
    assert spec_errors("UNKNOWN", {})
    assert format_idr(9_600_000) == "Rp9.600.000"
