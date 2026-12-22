"""Canaleta ranurada a partir del CAD REAL de un fabricante (vista superior), alargada a la longitud de cada tramo del cuadro.

La vista superior del catálogo es una muestra de `slice_len_mm` de longitud con el eje largo en Y y origen en la esquina
inferior izquierda. Un tramo de longitud L es UN SOLO bloque: la muestra repetida ⌊L / slice⌋ veces (sin las líneas de
testero interiores, para que no haya costuras) más el resto recortado: sus LÍNEAS se cortan en el plano de corte y los
arcos/elipses (ranuras) que lo cruzan se omiten. No se inventa geometría; la geometría de terceros solo existe en `private/`
y en los dibujos generados.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Any

from autocad_agentico.contracts.errors import CadError, CadErrorCode

EPS = 1e-6


@dataclass(frozen=True)
class ChannelAsset:
    """Canaleta homologada para el dibujo: bloque de la muestra y sus medidas (mm)."""

    block_name: str
    width_mm: float
    slice_len_mm: float
    stick_len_mm: float = 2000.0  # longitud comercial por barra (dato de catálogo), para la lista de materiales


def length_block_name(asset: ChannelAsset, length_mm: float) -> str:
    return f"{asset.block_name}_L{round(length_mm * 10)}"


def orient(rect: tuple[float, float, float, float], asset: ChannelAsset, tol: float = 0.5) -> tuple[bool, float]:
    """(horizontal, longitud) del rectángulo del tramo; exige que su lado corto coincida con el ancho de la canaleta real."""
    x0, y0, x1, y1 = rect
    horizontal = (x1 - x0) >= (y1 - y0)
    width, length = ((y1 - y0), (x1 - x0)) if horizontal else ((x1 - x0), (y1 - y0))
    if abs(width - asset.width_mm) > tol:
        raise CadError(
            CadErrorCode.VALIDATION_FAILED,
            f"el tramo de canaleta mide {width:g} mm de ancho y la canaleta homologada es de {asset.width_mm:g} mm",
        )
    if length <= EPS:
        raise CadError(CadErrorCode.VALIDATION_FAILED, "longitud de canaleta no positiva")
    return horizontal, length


def placement(rect: tuple[float, float, float, float], asset: ChannelAsset) -> tuple[str, tuple[float, float], float, float]:
    """Inserción única (bloque, punto, giro°, longitud) que cubre el rectángulo del tramo."""
    horizontal, length = orient(rect, asset)
    x0, y0, _x1, _y1 = rect
    name = length_block_name(asset, length)
    if horizontal:  # giro 90°: el bloque ocupa x ∈ [-length, 0] desde el punto de inserción
        return name, (x0 + length, y0), 90.0, length
    return name, (x0, y0), 0.0, length


def add_length_block(doc: Any, asset: ChannelAsset, length_mm: float) -> str:
    """Crea (si no existe) el bloque único de `length_mm` a partir del bloque de la muestra de `doc`."""
    from ezdxf import bbox

    name = length_block_name(asset, length_mm)
    if name in doc.blocks:
        return name
    sample = doc.blocks.get(asset.block_name)
    block = doc.blocks.new(name)
    full = int((length_mm + EPS) // asset.slice_len_mm)
    rest = length_mm - full * asset.slice_len_mm
    tiles = full + (1 if rest > EPS else 0)
    for k in range(tiles):
        offset = k * asset.slice_len_mm
        limit = asset.slice_len_mm if k < full else rest
        for entity in sample:
            if entity.dxftype() == "LINE":
                (ax, ay, _), (bx, by, _) = tuple(entity.dxf.start), tuple(entity.dxf.end)
                if _is_cap(ax, ay, bx, by, asset, at=0.0) and k > 0:
                    continue  # testero inicial de la muestra: solo en el primer tramo
                if _is_cap(ax, ay, bx, by, asset, at=asset.slice_len_mm) and k < tiles - 1:
                    continue  # testero final de la muestra: solo en el último tramo
                clipped = _clip_y(ax, ay, bx, by, limit)
                if clipped is None:
                    continue
                new = entity.copy()
                new.dxf.start, new.dxf.end = (clipped[0], clipped[1] + offset, 0.0), (clipped[2], clipped[3] + offset, 0.0)
                block.add_entity(new)
            else:
                box = bbox.extents([entity], fast=True)
                if box.has_data and box.extmax.y <= limit + EPS:
                    new = entity.copy()
                    new.translate(0.0, offset, 0.0)
                    block.add_entity(new)
    if rest > EPS:
        block.add_line((0.0, length_mm), (asset.width_mm, length_mm), dxfattribs={"layer": "0", "color": 0})  # testero del corte
    return name


def _is_cap(ax: float, ay: float, bx: float, by: float, asset: ChannelAsset, *, at: float) -> bool:
    """Línea horizontal de testero (a todo el ancho) en y = `at`."""
    return abs(ay - at) < 1e-4 and abs(by - at) < 1e-4 and abs(bx - ax) > asset.width_mm * 0.9


def _clip_y(ax: float, ay: float, bx: float, by: float, limit: float) -> tuple[float, float, float, float] | None:
    if ay <= limit + EPS and by <= limit + EPS:
        return ax, ay, bx, by
    if ay > limit + EPS and by > limit + EPS:
        return None
    t = (limit - ay) / (by - ay)
    x = ax + t * (bx - ax)
    return (ax, ay, x, limit) if ay <= limit else (x, limit, bx, by)


def sticks(total_length_mm: float, asset: ChannelAsset) -> int:
    """Barras comerciales mínimas para cubrir la longitud total (suponiendo que los sobrantes de corte se reaprovechan entre tramos)."""
    return math.ceil(total_length_mm / asset.stick_len_mm - EPS)
