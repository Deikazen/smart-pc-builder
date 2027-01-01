"""Validasi atribut katalog minimum untuk C01-C13 (docs/api-contract.md §5.1)."""

from typing import Any

CATEGORIES = ("CPU", "MB", "RAM", "GPU", "PSU", "STORAGE", "CASE", "COOLER")


def _is_int(value: Any) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def _is_text(value: Any) -> bool:
    return isinstance(value, str) and value.strip() != ""


def _check_text(specs: dict[str, Any], key: str, errors: list[str]) -> None:
    if not _is_text(specs.get(key)):
        errors.append(f"specs.{key} wajib berupa string nonkosong.")


def _check_positive_int(specs: dict[str, Any], key: str, errors: list[str]) -> None:
    value = specs.get(key)
    if not _is_int(value) or value <= 0:
        errors.append(f"specs.{key} wajib berupa integer positif.")


def _check_text_list(
    specs: dict[str, Any], key: str, errors: list[str]
) -> None:
    value = specs.get(key)
    if not isinstance(value, list) or not value:
        errors.append(f"specs.{key} wajib berupa daftar string tidak kosong.")
        return
    if any(not _is_text(item) for item in value):
        errors.append(f"specs.{key} hanya boleh berisi string nonkosong.")
    elif len(set(value)) != len(value):
        errors.append(f"specs.{key} tidak boleh berisi duplikat.")


def _check_connectors(specs: dict[str, Any], key: str, errors: list[str]) -> None:
    value = specs.get(key)
    if not isinstance(value, dict):
        errors.append(f"specs.{key} wajib berupa objek jumlah konektor.")
        return
    for connector, count in value.items():
        if not _is_text(connector):
            errors.append(f"specs.{key} memuat nama konektor tidak valid.")
        elif not _is_int(count) or count < 0:
            errors.append(f"specs.{key}.{connector} wajib berupa integer nonnegatif.")


def spec_errors(category: str, specs: Any) -> list[str]:
    if not isinstance(specs, dict):
        return ["specs wajib berupa objek."]
    errors: list[str] = []

    if category == "CPU":
        _check_text(specs, "socket", errors)
        _check_positive_int(specs, "power_w", errors)
        _check_text(specs, "cpu_support_id", errors)
    elif category == "MB":
        _check_text(specs, "socket", errors)
        _check_text_list(specs, "supported_cpu_ids", errors)
        _check_text(specs, "bios_version", errors)
        _check_text(specs, "ram_type", errors)
        _check_positive_int(specs, "ram_slots", errors)
        _check_positive_int(specs, "max_ram_gb", errors)
        _check_positive_int(specs, "max_ram_per_module_gb", errors)
        _check_text(specs, "form_factor", errors)
        _check_connectors(specs, "required_connectors", errors)
        storage_support = specs.get("storage_support")
        if not isinstance(storage_support, list) or not storage_support:
            errors.append(
                "specs.storage_support wajib berupa daftar dukungan storage tidak kosong."
            )
        else:
            for index, entry in enumerate(storage_support):
                if not isinstance(entry, dict):
                    errors.append(f"specs.storage_support[{index}] wajib berupa objek.")
                    continue
                if not _is_text(entry.get("interface")):
                    errors.append(
                        f"specs.storage_support[{index}].interface wajib string nonkosong."
                    )
                form_factors = entry.get("form_factors")
                if (
                    not isinstance(form_factors, list)
                    or not form_factors
                    or any(not _is_text(item) for item in form_factors)
                ):
                    errors.append(
                        f"specs.storage_support[{index}].form_factors wajib daftar string nonkosong."
                    )
                elif len(set(form_factors)) != len(form_factors):
                    errors.append(
                        f"specs.storage_support[{index}].form_factors tidak boleh duplikat."
                    )
    elif category == "RAM":
        _check_text(specs, "ram_type", errors)
        _check_positive_int(specs, "capacity_gb", errors)
        _check_positive_int(specs, "module_count", errors)
    elif category == "GPU":
        _check_positive_int(specs, "length_mm", errors)
        _check_positive_int(specs, "power_w", errors)
        _check_connectors(specs, "required_connectors", errors)
    elif category == "PSU":
        _check_positive_int(specs, "wattage_w", errors)
        _check_text(specs, "form_factor", errors)
        _check_connectors(specs, "connectors", errors)
    elif category == "STORAGE":
        _check_text(specs, "interface", errors)
        _check_text(specs, "form_factor", errors)
        _check_positive_int(specs, "capacity_gb", errors)
    elif category == "CASE":
        _check_text_list(specs, "supported_mb_form_factors", errors)
        _check_text_list(specs, "supported_psu_form_factors", errors)
        _check_positive_int(specs, "max_gpu_length_mm", errors)
        _check_positive_int(specs, "max_cooler_height_mm", errors)
    elif category == "COOLER":
        _check_text_list(specs, "supported_sockets", errors)
        _check_positive_int(specs, "height_mm", errors)
        _check_positive_int(specs, "cooling_capacity_w", errors)
    else:
        errors.append(f"Kategori tidak dikenal: {category}.")
    return errors


def spec_errors_for_component(component: dict[str, Any]) -> list[str]:
    return spec_errors(str(component.get("category", "")), component.get("specs"))
