"""Registry dan evaluator constraint C01-C13 (docs/api-contract.md §4.2)."""

from __future__ import annotations

from typing import Any

CATEGORIES = ("CPU", "MB", "RAM", "GPU", "PSU", "STORAGE", "CASE", "COOLER")

SYMBOLS = {
    "CPU": "P",
    "MB": "M",
    "RAM": "R",
    "GPU": "G",
    "PSU": "U",
    "STORAGE": "S",
    "CASE": "K",
    "COOLER": "H",
}

RULE_ORDER = tuple(f"C{index:02d}" for index in range(1, 14))

RULE_LABELS = {
    "C01": "Kesesuaian socket",
    "C02": "Dukungan CPU dan BIOS",
    "C03": "Tipe RAM",
    "C04": "Kapasitas dan slot RAM",
    "C05": "Interface dan form factor storage",
    "C06": "Form factor motherboard",
    "C07": "Clearance GPU",
    "C08": "Socket dan kapasitas cooler",
    "C09": "Clearance cooler",
    "C10": "Form factor PSU",
    "C11": "Estimasi daya PSU",
    "C12": "Konektor PSU",
    "C13": "Anggaran",
}

RULE_SCOPES: dict[str, tuple[str, ...]] = {
    "C01": ("CPU", "MB"),
    "C02": ("CPU", "MB"),
    "C03": ("MB", "RAM"),
    "C04": ("MB", "RAM"),
    "C05": ("MB", "STORAGE"),
    "C06": ("MB", "CASE"),
    "C07": ("GPU", "CASE"),
    "C08": ("CPU", "COOLER"),
    "C09": ("COOLER", "CASE"),
    "C10": ("PSU", "CASE"),
    "C11": ("CPU", "GPU", "PSU"),
    "C12": ("PSU", "GPU", "MB"),
    "C13": CATEGORIES,
}

CONFLICT_CODES = {
    "C01": "SOCKET_MISMATCH",
    "C02": "CPU_SUPPORT_MISMATCH",
    "C03": "RAM_TYPE_MISMATCH",
    "C04": "RAM_CAPACITY_EXCEEDED",
    "C05": "STORAGE_UNSUPPORTED",
    "C06": "MB_FORM_FACTOR_UNSUPPORTED",
    "C07": "GPU_TOO_LONG",
    "C08": "COOLER_INCOMPATIBLE",
    "C09": "COOLER_TOO_TALL",
    "C10": "PSU_FORM_FACTOR_UNSUPPORTED",
    "C11": "PSU_WATTAGE_INSUFFICIENT",
    "C12": "PSU_CONNECTORS_INSUFFICIENT",
    "C13": "BUDGET_EXCEEDED",
}


def format_idr(amount: int) -> str:
    return "Rp" + f"{int(amount):,}".replace(",", ".")


def required_psu_w(cpu_power_w: int, gpu_power_w: int) -> int:
    """ceil(1.25 * (CPU W + GPU W + 50)) tanpa floating point."""
    return (5 * (cpu_power_w + gpu_power_w + 50) + 3) // 4


def rule_holds(rule_id: str, values: dict[str, dict[str, Any]], budget_idr: int) -> bool:
    """Evaluasi satu constraint atas komponen terpilih (dict kategori -> record)."""
    if rule_id == "C13":
        return sum(int(values[category]["price_idr"]) for category in CATEGORIES) <= budget_idr

    specs = {category: values[category]["specs"] for category in values}

    if rule_id == "C01":
        return specs["CPU"]["socket"] == specs["MB"]["socket"]
    if rule_id == "C02":
        mb = specs["MB"]
        return (
            specs["CPU"]["cpu_support_id"] in mb["supported_cpu_ids"]
            and str(mb["bios_version"]).strip() != ""
        )
    if rule_id == "C03":
        return specs["MB"]["ram_type"] == specs["RAM"]["ram_type"]
    if rule_id == "C04":
        mb = specs["MB"]
        ram = specs["RAM"]
        return (
            ram["module_count"] <= mb["ram_slots"]
            and ram["capacity_gb"] <= mb["max_ram_gb"]
            and ram["capacity_gb"] <= mb["max_ram_per_module_gb"] * ram["module_count"]
        )
    if rule_id == "C05":
        storage = specs["STORAGE"]
        return any(
            entry["interface"] == storage["interface"]
            and storage["form_factor"] in entry["form_factors"]
            for entry in specs["MB"]["storage_support"]
        )
    if rule_id == "C06":
        return specs["MB"]["form_factor"] in specs["CASE"]["supported_mb_form_factors"]
    if rule_id == "C07":
        return specs["GPU"]["length_mm"] <= specs["CASE"]["max_gpu_length_mm"]
    if rule_id == "C08":
        cpu = specs["CPU"]
        cooler = specs["COOLER"]
        return (
            cpu["socket"] in cooler["supported_sockets"]
            and cooler["cooling_capacity_w"] >= cpu["power_w"]
        )
    if rule_id == "C09":
        return specs["COOLER"]["height_mm"] <= specs["CASE"]["max_cooler_height_mm"]
    if rule_id == "C10":
        return specs["PSU"]["form_factor"] in specs["CASE"]["supported_psu_form_factors"]
    if rule_id == "C11":
        required = required_psu_w(specs["CPU"]["power_w"], specs["GPU"]["power_w"])
        return specs["PSU"]["wattage_w"] >= required
    if rule_id == "C12":
        needed: dict[str, int] = {}
        for source in (specs["GPU"]["required_connectors"], specs["MB"]["required_connectors"]):
            for connector, count in source.items():
                needed[connector] = needed.get(connector, 0) + count
        available = specs["PSU"]["connectors"]
        return all(available.get(connector, 0) >= count for connector, count in needed.items())
    raise ValueError(f"Rule tidak dikenal: {rule_id}")


def separation_reason(
    rule_id: str,
    variable: str,
    sku: str,
    domains: dict[str, list[str]],
    component_index: dict[tuple[str, str], dict[str, Any]],
) -> str:
    """Alasan eliminasi yang deterministik dan dapat dibaca pengguna."""

    def single(category: str) -> dict[str, Any] | None:
        skus = domains.get(category, [])
        if len(skus) != 1:
            return None
        return component_index.get((category, skus[0]))

    if rule_id == "C01":
        if variable == "MB":
            cpu = single("CPU")
            if cpu:
                return (
                    f"Socket {component_index[('MB', sku)]['specs']['socket']} tidak cocok "
                    f"dengan CPU {cpu['specs']['socket']}."
                )
        elif variable == "CPU":
            mb = single("MB")
            if mb:
                return (
                    f"Socket CPU {component_index[('CPU', sku)]['specs']['socket']} tidak cocok "
                    f"dengan motherboard {mb['specs']['socket']}."
                )
    elif rule_id == "C03":
        if variable == "RAM":
            mb = single("MB")
            if mb:
                return (
                    f"Motherboard {mb['specs']['ram_type']} tidak mendukung RAM "
                    f"{component_index[('RAM', sku)]['specs']['ram_type']}."
                )
        elif variable == "MB":
            ram = single("RAM")
            if ram:
                return (
                    f"Motherboard {component_index[('MB', sku)]['specs']['ram_type']} tidak mendukung RAM "
                    f"{ram['specs']['ram_type']}."
                )
    return f"{RULE_LABELS[rule_id]} tidak terpenuhi untuk {sku}."
