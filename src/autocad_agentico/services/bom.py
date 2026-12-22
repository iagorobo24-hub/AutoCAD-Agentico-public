"""E-06/E-08: lista de materiales desde el encargo y derivado sin datos económicos para modelos en la nube.

La lista sale del ENCARGO y el catálogo, y se contrasta con el dibujo releído; precios solo si el operador aporta una
consulta con tarifa, fecha, moneda y unidad. Bornas, canaletas y accesorios (E-03/E-04) constan como pendientes, nunca como cero.
"""

from __future__ import annotations

import csv
import io
from collections import Counter
from collections.abc import Callable
from typing import Any

PRICE_FIELDS = ("price", "unit", "currency", "tariff", "tariff_date")
PENDING_SECTIONS = ("bornas_y_accesorios", "canaletas_y_accesorios", "consumibles_estimados")
TEMPLATE_COLUMNS = ("posicion", "fabricante", "referencia", "descripcion", "cantidad", "etiquetas", "origen")
ECONOMIC_KEYS = frozenset({"price", "precio", "pvp", "tarifa", "tariff", "tariff_date", "discount", "descuento", "cost", "coste", "margin", "margen", "currency", "moneda", "unit_price"})

PriceLookup = Callable[[str, str], dict[str, Any] | None]


def build_bom(order, resolve, info=None, *, price_lookup: PriceLookup | None = None, template_version: str = "borrador-0") -> dict[str, Any]:
    lines, problems = [], []
    drawn = Counter()
    if info is not None:
        drawn = Counter(e["attribs"].get("ASSET_ID") for e in info.entities if e["type"] == "INSERT")
    for pos, comp in enumerate(order.components, 1):
        asset = resolve(comp.manufacturer, comp.reference)
        line: dict[str, Any] = {
            "posicion": pos, "fabricante": comp.manufacturer, "referencia": comp.reference,
            "descripcion": getattr(asset, "title", None), "cantidad": comp.quantity, "etiquetas": list(comp.tags),
            "origen": "montado_en_cad", "precio": None,
        }
        if asset is None:
            problems.append(f"{comp.manufacturer}/{comp.reference}: sin entrada en catálogo")
        if info is not None:
            found = drawn.get(f"{comp.manufacturer}/{comp.reference}", 0)
            line["cantidad_en_dibujo"] = found
            if found != comp.quantity:
                problems.append(f"{comp.manufacturer}/{comp.reference}: encargo {comp.quantity}, dibujo {found}")
        if price_lookup is not None:
            quote = price_lookup(comp.manufacturer, comp.reference)
            if quote is None or any(quote.get(k) in (None, "") for k in PRICE_FIELDS):
                line["precio"] = {"estado": "faltante", "faltan": [k for k in PRICE_FIELDS if not quote or quote.get(k) in (None, "")]}
            else:
                line["precio"] = {"estado": "ok", **{k: quote[k] for k in PRICE_FIELDS},
                                  **{k: quote[k] for k in ('source_sha256', 'source_path') if quote.get(k)}}
        lines.append(line)
    return {
        "template_version": template_version, "lines": lines, "problems": problems,
        "pendientes": list(PENDING_SECTIONS), "coincide_con_cad": info is not None and not problems,
        "completa": False,  # hasta E-03/E-04 las secciones pendientes no están calculadas
    }


def bom_csv(bom: dict[str, Any]) -> str:
    out = io.StringIO()
    writer = csv.writer(out, delimiter=";", lineterminator="\n")
    writer.writerow(TEMPLATE_COLUMNS)
    for line in bom["lines"]:
        writer.writerow([line["posicion"], line["fabricante"], line["referencia"], line["descripcion"] or "", line["cantidad"], ",".join(line["etiquetas"]), line["origen"]])
    return out.getvalue()


def cloud_view(bom: dict[str, Any]) -> dict[str, Any]:
    """Derivado para enviar a un modelo: campos permitidos por lista blanca; los económicos nunca salen."""
    allowed = ("posicion", "fabricante", "referencia", "descripcion", "cantidad", "etiquetas", "origen")
    return {"lines": [{k: line[k] for k in allowed if k in line} for line in bom["lines"]], "pendientes": list(bom["pendientes"])}


def assert_no_economic_data(data: Any, path: str = "$") -> None:
    """Defensa adicional: recorre cualquier estructura y rechaza claves económicas."""
    if isinstance(data, dict):
        for key, value in data.items():
            if str(key).lower() in ECONOMIC_KEYS:
                raise ValueError(f"dato económico en la exportación: {path}.{key}")
            assert_no_economic_data(value, f"{path}.{key}")
    elif isinstance(data, (list, tuple)):
        for i, value in enumerate(data):
            assert_no_economic_data(value, f"{path}[{i}]")
