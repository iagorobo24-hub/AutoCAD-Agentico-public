"""Identidad CAD en XDATA. No es firma digital ni autorización eléctrica.

El TAG en XDATA se contrasta con el TAG del atributo y con el encargo.
XDATA solo acredita que la entidad lleva la marca; puede modificarse con
herramientas CAD y por tanto no sustituye hashes, revisiones ni revisión humana.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from autocad_agentico.contracts.errors import CadError, CadErrorCode

APPID = "AGCAD_CAD"
PREFIX = "COMPONENT:1:"


def encode(tag: str) -> str:
    if not isinstance(tag, str) or not tag or len(tag) > 64 or not tag.isascii() or any(
        not (char.isalnum() or char in "_-") for char in tag
    ):
        raise CadError(CadErrorCode.VALIDATION_FAILED, "TAG XDATA no válido")
    return PREFIX + tag


def verify_inserts(entities: list[dict[str, Any]], handles: Mapping[str, str], *,
                   require_all: bool) -> bool:
    """Rechaza suplantaciones parciales o marcas contradictorias, incluso sin require_all.

    Devuelve True únicamente si todas las instancias esperadas llevan su marca.
    """
    by_handle = {str(e.get("handle", "")).upper(): e for e in entities if e.get("type") == "INSERT"}
    values = []
    for tag, handle in handles.items():
        entity = by_handle.get(handle.upper())
        if entity is None:
            raise CadError(CadErrorCode.VALIDATION_FAILED, f"XDATA: falta INSERT del TAG {tag}")
        mark = entity.get("cad_id")
        if mark not in (None, "", encode(tag)):
            raise CadError(CadErrorCode.VALIDATION_FAILED, f"XDATA: etiqueta discordante en {tag}")
        if entity.get("attribs", {}).get("TAG") != tag:
            raise CadError(CadErrorCode.VALIDATION_FAILED, f"XDATA: atributo TAG incoherente en {tag}")
        values.append(bool(mark))
    if values and any(values) and not all(values):
        raise CadError(CadErrorCode.VALIDATION_FAILED, "XDATA: identidad de componentes incompleta")
    if require_all and not all(values):
        raise CadError(CadErrorCode.VALIDATION_FAILED, "XDATA: se exige identidad de todas las entidades")
    return all(values)
