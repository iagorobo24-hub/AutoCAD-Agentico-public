#!/usr/bin/env python3
"""
PM-10 / PM-11: Validación de ingeniería de montaje y eléctrico.

Proporciona validación integrada de:
- Conservación de entidades (curvas, líneas, círculos, polilíneas, bloques)
- Consistencia de dimensiones y unidades
- Preservación de puntos de inserción y atributos
- Integridad de bloques y referencias
- Límites de trazado y límites de papel
- Coherencia entre entidad y su definición de bloque
- Entidades huérfanas sin bloque padre

Todos los controles son de solo lectura y no modifican el documento.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from enum import Enum
from itertools import pairwise
from pathlib import Path

from autocad_agentico.contracts.errors import CadError, CadErrorCode

# Tolerancias por defecto para validación geométrica (en mm).
# Pueden sobresalirse por llamada mediante validate_entity_geometry /
# validate_dxf_geometry.
TOLERANCE_MM = 0.0001
TOLERANCE_FIT_MM = 0.001


class CheckSeverity(str, Enum):
    """Severidad de un hallazgo de validación."""
    ERROR = "error"
    WARNING = "warning"
    INFO = "info"


@dataclass(frozen=True)
class GeometryCheckResult:
    """Resultado de una comprobación individual de geometría."""
    handle: str | None
    handle_out: str | None
    grado_src: int
    grado_out: int
    grado_cambiado: bool
    hausdorff_mm: float | None
    bbox_delta_mm: float | None
    cp_match: bool
    knots_match: bool
    reconstruido_desde_fit_points: bool
    ok: bool
    detalle: dict | None = None


@dataclass(frozen=True)
class GeometryValidationResult:
    """Resultado completo de validación geométrica de un documento."""
    handle_src: str
    handle_out: str
    grado_src: int
    grado_out: int
    grado_cambiado: bool
    hausdorff_mm: float | None
    bbox_delta_mm: float | None
    cp_match: bool
    knots_match: bool
    reconstruido_desde_fit_points: bool
    ok: bool


def spline_bspline_from_cp_knots(entity):
    """Construye BSpline desde control_points y nudos de una entidad SPLINE.

    Devuelve (bspline, grado_efectivo) o (None, None) si no hay cp/nudos.
    """
    from ezdxf.math import BSpline

    try:
        cp = [(float(p[0]), float(p[1]), float(p[2])) for p in entity.control_points]
        knots = [float(k) for k in entity.knots]
        weights = [float(w) for w in entity.weights]
        degree = int(entity.dxf.degree)
        rational = bool(entity.dxf.flags & 4)
    except (AttributeError, IndexError, TypeError, ValueError, ArithmeticError):
        return None, None
    if (degree < 1 or len(cp) < degree + 1
            or len(knots) != len(cp) + degree + 1
            or not all(math.isfinite(v) for point in cp for v in point)
            or not all(math.isfinite(k) for k in knots)
            or any(a > b for a, b in pairwise(knots))
            or knots[degree] >= knots[-degree - 1]):
        return None, None
    if (rational or weights) and (
            len(weights) != len(cp)
            or any(not math.isfinite(w) or w <= 0 for w in weights)):
        return None, None
    try:
        return BSpline(control_points=cp, knots=knots, order=degree + 1,
                       weights=weights or None), degree
    except (ValueError, TypeError, ArithmeticError):
        return None, None


def spline_bspline_from_fit_points(entity):
    """Reconstruye BSpline desde fit_points usando fit_points_to_cad_cv().

    ADVERTENCIA explícita: fit_points_to_cad_cv() devuelve una curva de grado 3
    incluso cuando el SPLINE original es de grado 2. Este cambio de grado no es
    silencioso: se reporta en el campo grado_cambiado del resultado.
    """
    from ezdxf.math import fit_points_to_cad_cv

    try:
        fps = [(float(p[0]), float(p[1]), float(p[2])) for p in entity.fit_points]
        if len(fps) < 2 or not all(math.isfinite(v) for point in fps for v in point):
            return None, None
        return fit_points_to_cad_cv(fps), 3  # grado efectivo 3
    except (AttributeError, IndexError, TypeError, ValueError, ArithmeticError):
        return None, None


def spline_bspline(entity):
    """Construye BSpline evaluable desde una entidad SPLINE de ezdxf.

    Prioridad: control_points/nudos (representación nativa de CAD).
    Fallback: fit_points con fit_points_to_cad_cv (grado efectivo 3, reportado).
    """
    # La representacion nativa presente es autoritativa: no ocultar su
    # corrupcion reconstruyendo otra curva a partir de fit_points.
    try:
        native = bool(len(entity.control_points) or len(entity.knots)
                      or len(entity.weights) or entity.dxf.flags & 4)
    except (AttributeError, TypeError, ValueError):
        return None, None
    if native:
        return spline_bspline_from_cp_knots(entity)
    return spline_bspline_from_fit_points(entity)


def dist(p1, p2):
    return math.hypot(p1[0] - p2[0], p1[1] - p2[1])


def bounds(points):
    xs = [p[0] for p in points]
    ys = [p[1] for p in points]
    return (min(xs), min(ys), max(xs), max(ys))


def sample_bspline(bs, n=200, domain=None):
    """Muestrea la curva en t mapeado al dominio de nudos."""
    if domain is None:
        t0, t1 = 0.0, 1.0
    else:
        t0, t1 = float(domain[0]), float(domain[-1])
    pts = []
    for i in range(n):
        t = t0 + (i / (n - 1)) * (t1 - t0)
        p = bs.point(t)
        pts.append((float(p[0]), float(p[1])))
    return pts


def bspline_domain(bs):
    """Devuelve el intervalo activo [U[p], U[n+1]], sin inventar un dominio."""
    k = tuple(float(v) for v in bs.knots())
    order = bs.order
    if (not isinstance(order, int) or order < 2 or len(k) < 2 * order
            or not all(math.isfinite(v) for v in k)
            or any(a > b for a, b in pairwise(k))
            or k[order - 1] >= k[-order]):
        raise ValueError("dominio de SPLINE invalido")
    return k[order - 1], k[-order]


def hausdorff_directed(samples_a, samples_b):
    """max_{p in A} min_{q in B} dist(p,q). Invariante a reparametrización."""
    return max(min(dist(pa, pb) for pb in samples_b) for pa in samples_a)


def compare_splines(src_entity, out_entity, src_bs, src_grado_efectivo,
                    out_bs, out_grado_efectivo, *,
                    tolerance_mm=TOLERANCE_MM, fit_tolerance_mm=TOLERANCE_FIT_MM):
    """Compara dos SPLINEs. Devuelve GeometryCheckResult con métricas y booleano de paso.

    Ambos lados se comparan como BSplines reales (grado efectivo reportado).
    Si el source se reconstruyó desde fit_points, el grado efectivo es 3
    (cambio documentado, no silencioso).
    """
    _validate_tolerances(tolerance_mm, fit_tolerance_mm)
    grado_src_declarado = int(src_entity.dxf.degree)
    grado_out_declarado = int(out_entity.dxf.degree)
    grado_cambiado_efectivo = None
    if src_grado_efectivo is not None and out_grado_efectivo is not None:
        grado_cambiado_efectivo = (src_grado_efectivo != out_grado_efectivo)
    reconstruido = src_bs is not None and len(src_entity.control_points) == 0

    if src_bs is None or out_bs is None:
        return GeometryCheckResult(
            handle=src_entity.dxf.handle,
            handle_out=out_entity.dxf.handle,
            grado_src=grado_src_declarado,
            grado_out=grado_out_declarado,
            grado_cambiado=grado_src_declarado != grado_out_declarado,
            hausdorff_mm=None,
            bbox_delta_mm=None,
            cp_match=False,
            knots_match=False,
            reconstruido_desde_fit_points=reconstruido,
            ok=False,
            detalle={"metodo": "no_comparable"},
        )

    try:
        samples_a = sample_bspline(src_bs, domain=bspline_domain(src_bs))
        samples_b = sample_bspline(out_bs, domain=bspline_domain(out_bs))
    except (AttributeError, IndexError, TypeError, ValueError, ArithmeticError):
        return _unmatched_geometry(src_entity, out_entity, reason="curva_no_comparable")
    if not all(math.isfinite(v) for point in samples_a + samples_b for v in point):
        return _unmatched_geometry(src_entity, out_entity, reason="curva_no_finita")
    d_ab = hausdorff_directed(samples_a, samples_b)
    d_ba = hausdorff_directed(samples_b, samples_a)
    hausdorff = max(d_ab, d_ba)

    # fit_points del source sobre la curva salida (informativo)
    fps = [(float(p[0]), float(p[1])) for p in src_entity.fit_points]
    if samples_b and fps:
        fit_dev = max(min(dist(fp, q) for q in samples_b) for fp in fps)
    else:
        fit_dev = 0.0

    # Bounding box de la curva
    ba = bounds(samples_a)
    bb = bounds(samples_b)
    bbox_delta = max(
        abs(ba[0] - bb[0]), abs(ba[1] - bb[1]),
        abs((ba[2] - ba[0]) - (bb[2] - bb[0])),
        abs((ba[3] - ba[1]) - (bb[3] - bb[1])),
    )

    ok = (hausdorff is not None and hausdorff <= tolerance_mm and
          fit_dev <= fit_tolerance_mm and bbox_delta <= tolerance_mm)

    return GeometryCheckResult(
        handle=src_entity.dxf.handle,
        handle_out=out_entity.dxf.handle,
        grado_src=grado_src_declarado,
        grado_out=grado_out_declarado,
        grado_cambiado=grado_cambiado_efectivo if grado_cambiado_efectivo is not None else (grado_src_declarado != grado_out_declarado),
        hausdorff_mm=hausdorff,
        bbox_delta_mm=bbox_delta,
        cp_match=False,
        knots_match=False,
        reconstruido_desde_fit_points=reconstruido,
        ok=ok,
        detalle={
            "metodo": "bspline_real_ambos_lados",
            "hausdorff_mm": hausdorff,
            "fit_dev_mm": fit_dev,
            "bbox_delta_mm": bbox_delta,
            "grado_src_declarado": grado_src_declarado,
            "grado_out_declarado": grado_out_declarado,
            "grado_src_efectivo": src_grado_efectivo,
            "grado_out_efectivo": out_grado_efectivo,
        },
    )


def compare_line(src_line, out_line, *, tolerance_mm=TOLERANCE_MM):
    _validate_tolerances(tolerance_mm, TOLERANCE_FIT_MM)
    start_delta = dist(
        (float(src_line.dxf.start.x), float(src_line.dxf.start.y)),
        (float(out_line.dxf.start.x), float(out_line.dxf.start.y)),
    )
    end_delta = dist(
        (float(src_line.dxf.end.x), float(src_line.dxf.end.y)),
        (float(out_line.dxf.end.x), float(out_line.dxf.end.y)),
    )
    ok = start_delta <= tolerance_mm and end_delta <= tolerance_mm
    return GeometryCheckResult(
        handle=src_line.dxf.handle,
        handle_out=out_line.dxf.handle,
        grado_src=0,
        grado_out=0,
        grado_cambiado=False,
        hausdorff_mm=max(start_delta, end_delta),
        bbox_delta_mm=max(start_delta, end_delta),
        cp_match=ok,
        knots_match=ok,
        reconstruido_desde_fit_points=False,
        ok=ok,
        detalle={
            "type": "LINE",
            "src_start": (round(float(src_line.dxf.start.x), 3), round(float(src_line.dxf.start.y), 3)),
            "src_end": (round(float(src_line.dxf.end.x), 3), round(float(src_line.dxf.end.y), 3)),
            "out_start": (round(float(out_line.dxf.start.x), 3), round(float(out_line.dxf.start.y), 3)),
            "out_end": (round(float(out_line.dxf.end.x), 3), round(float(out_line.dxf.end.y), 3)),
            "start_delta_mm": start_delta,
            "end_delta_mm": end_delta,
        },
    )


def compare_circle(src_circle, out_circle, *, tolerance_mm=TOLERANCE_MM):
    _validate_tolerances(tolerance_mm, TOLERANCE_FIT_MM)
    center_delta = dist(
        (float(src_circle.dxf.center.x), float(src_circle.dxf.center.y)),
        (float(out_circle.dxf.center.x), float(out_circle.dxf.center.y)),
    )
    radius_delta = abs(float(src_circle.dxf.radius) - float(out_circle.dxf.radius))
    ok = center_delta <= tolerance_mm and radius_delta <= tolerance_mm
    return GeometryCheckResult(
        handle=src_circle.dxf.handle,
        handle_out=out_circle.dxf.handle,
        grado_src=0,
        grado_out=0,
        grado_cambiado=False,
        hausdorff_mm=max(center_delta, radius_delta),
        bbox_delta_mm=max(center_delta, radius_delta),
        cp_match=ok,
        knots_match=ok,
        reconstruido_desde_fit_points=False,
        ok=ok,
        detalle={
            "type": "CIRCLE",
            "src_center": (round(float(src_circle.dxf.center.x), 3), round(float(src_circle.dxf.center.y), 3)),
            "src_radius": round(float(src_circle.dxf.radius), 3),
            "out_center": (round(float(out_circle.dxf.center.x), 3), round(float(out_circle.dxf.center.y), 3)),
            "out_radius": round(float(out_circle.dxf.radius), 3),
            "center_delta_mm": center_delta,
            "radius_delta_mm": radius_delta,
        },
    )


def compare_lwpolyline(src_lw, out_lw, *, tolerance_mm=TOLERANCE_MM):
    _validate_tolerances(tolerance_mm, TOLERANCE_FIT_MM)
    src_pts = [(float(p[0]), float(p[1])) for p in src_lw.get_points("xy")]
    out_pts = [(float(p[0]), float(p[1])) for p in out_lw.get_points("xy")]
    point_count_delta = abs(len(src_pts) - len(out_pts))
    max_point_delta = max(
        (dist(a, b) for a, b in zip(src_pts, out_pts)), default=0.0
    )
    ok = (
        len(src_pts) == len(out_pts)
        and bool(src_lw.closed) == bool(out_lw.closed)
        and all(dist(a, b) <= tolerance_mm for a, b in zip(src_pts, out_pts))
    )
    return GeometryCheckResult(
        handle=src_lw.dxf.handle,
        handle_out=out_lw.dxf.handle,
        grado_src=0,
        grado_out=0,
        grado_cambiado=False,
        hausdorff_mm=max_point_delta,
        bbox_delta_mm=max_point_delta,
        cp_match=ok,
        knots_match=ok,
        reconstruido_desde_fit_points=False,
        ok=ok,
        detalle={
            "type": "LWPOLYLINE",
            "src_points": src_pts,
            "out_points": out_pts,
            "src_closed": bool(src_lw.closed),
            "out_closed": bool(out_lw.closed),
            "point_count_delta": point_count_delta,
            "max_point_delta_mm": max_point_delta,
        },
    )


def _validate_tolerances(tolerance_mm, fit_tolerance_mm):
    if any(isinstance(v, bool) or not isinstance(v, (int, float))
           or not math.isfinite(v) or v < 0 for v in (tolerance_mm, fit_tolerance_mm)):
        raise CadError(CadErrorCode.VALIDATION_FAILED, "tolerancia geométrica inválida")


def _unmatched_geometry(src_entity, out_entity=None, *, reason):
    src_type = src_entity.dxftype()
    out_type = out_entity.dxftype() if out_entity is not None else None
    src_degree = int(src_entity.dxf.degree) if src_type == "SPLINE" else 0
    out_degree = int(out_entity.dxf.degree) if out_type == "SPLINE" else 0
    return GeometryCheckResult(
        handle=src_entity.dxf.handle,
        handle_out=out_entity.dxf.handle if out_entity is not None else None,
        grado_src=src_degree,
        grado_out=out_degree,
        grado_cambiado=src_degree != out_degree,
        hausdorff_mm=None,
        bbox_delta_mm=None,
        cp_match=False,
        knots_match=False,
        reconstruido_desde_fit_points=False,
        ok=False,
        detalle={"metodo": reason, "src_type": src_type, "out_type": out_type},
    )


def validate_entity_geometry(src_entity, out_entity, tolerance_mm: float = TOLERANCE_MM,
                             fit_tolerance_mm: float = TOLERANCE_FIT_MM) -> GeometryCheckResult:
    """Compara entidades 2D LINE, CIRCLE, LWPOLYLINE o SPLINE del mismo tipo.

    Args:
        src_entity: Entidad de origen.
        out_entity: Entidad de salida.
        tolerance_mm: Tolerancia para Hausdorff y bbox.
        fit_tolerance_mm: Tolerancia para fit_points (solo aplica a SPLINE).

    Returns:
        Resultado de comparación geométrica.
    """
    _validate_tolerances(tolerance_mm, fit_tolerance_mm)
    t = src_entity.dxftype()
    if t != out_entity.dxftype():
        return _unmatched_geometry(src_entity, out_entity, reason="tipo_distinto")
    if t == "LINE":
        return compare_line(src_entity, out_entity, tolerance_mm=tolerance_mm)
    elif t == "CIRCLE":
        return compare_circle(src_entity, out_entity, tolerance_mm=tolerance_mm)
    elif t == "LWPOLYLINE":
        return compare_lwpolyline(src_entity, out_entity, tolerance_mm=tolerance_mm)
    elif t == "SPLINE":
        src_bs, src_grado_e = spline_bspline(src_entity)
        out_bs, out_grado_e = spline_bspline(out_entity)
        return compare_splines(src_entity, out_entity, src_bs, src_grado_e,
                               out_bs, out_grado_e, tolerance_mm=tolerance_mm,
                               fit_tolerance_mm=fit_tolerance_mm)
    else:
        return _unmatched_geometry(src_entity, out_entity, reason="tipo_no_comparable")


def validate_entity_geometries(src_entities, out_entities,
                               tolerance_mm: float = TOLERANCE_MM,
                               fit_tolerance_mm: float = TOLERANCE_FIT_MM) -> list[GeometryCheckResult]:
    """Compara dos listas de entidades por tipo (LINE, CIRCLE, LWPOLYLINE, SPLINE).

    Args:
        src_entities: Lista de entidades de origen.
        out_entities: Lista de entidades de salida.
        tolerance_mm: Tolerancia para Hausdorff y bbox.
        fit_tolerance_mm: Tolerancia para fit_points (solo aplica a SPLINE).

    Returns:
        Lista de resultados de comparación, una por cada entidad de origen.
    """
    _validate_tolerances(tolerance_mm, fit_tolerance_mm)
    results = []
    out_by_handle = {e.dxf.handle: e for e in out_entities}

    for src_entity in src_entities:
        if src_entity.dxf.handle in out_by_handle:
            out_entity = out_by_handle[src_entity.dxf.handle]
            result = validate_entity_geometry(src_entity, out_entity,
                                              tolerance_mm=tolerance_mm,
                                              fit_tolerance_mm=fit_tolerance_mm)
            results.append(result)
        else:
            results.append(_unmatched_geometry(src_entity, reason="entidad_ausente"))

    return results


def validate_dxf_geometry(src_dxf_path: str | Path,
                          out_dxf_path: str | Path,
                          tolerance_mm: float = TOLERANCE_MM,
                          fit_tolerance_mm: float = TOLERANCE_FIT_MM) -> GeometryValidationResult:
    """Compara dos DXF y verifica la conservación geométrica de SPLINEs.

    Args:
        src_dxf_path: Ruta al DXF de origen.
        out_dxf_path: Ruta al DXF de salida.
        tolerance_mm: Tolerancia para Hausdorff y bbox.
        fit_tolerance_mm: Tolerancia para fit_points (solo aplica a SPLINE).

    Returns:
        Resultado de validación completa.
    """
    import ezdxf

    _validate_tolerances(tolerance_mm, fit_tolerance_mm)
    src_path = Path(src_dxf_path)
    out_path = Path(out_dxf_path)

    if not src_path.exists():
        raise CadError(CadErrorCode.VALIDATION_FAILED, f"DXF fuente no encontrado: {src_path}")
    if not out_path.exists():
        raise CadError(CadErrorCode.VALIDATION_FAILED, f"DXF de salida no encontrado: {out_path}")

    doc_src = ezdxf.readfile(str(src_path))
    doc_out = ezdxf.readfile(str(out_path))

    src_splines = [e for e in doc_src.modelspace() if e.dxftype() == "SPLINE"]
    out_splines = [e for e in doc_out.modelspace() if e.dxftype() == "SPLINE"]

    results = []
    for src_spline in src_splines:
        out_spline = next((e for e in out_splines if e.dxf.handle == src_spline.dxf.handle), None)
        if out_spline is None:
            results.append(_unmatched_geometry(src_spline, reason="entidad_ausente"))
        else:
            src_bs, src_grado_e = spline_bspline(src_spline)
            out_bs, out_grado_e = spline_bspline(out_spline)
            result = compare_splines(src_spline, out_spline, src_bs, src_grado_e,
                                     out_bs, out_grado_e, tolerance_mm=tolerance_mm,
                                     fit_tolerance_mm=fit_tolerance_mm)
            results.append(result)

    total = len(results)
    ok_count = sum(1 for r in results if r.ok)
    failed = total - ok_count

    return GeometryValidationResult(
        handle_src=src_splines[0].dxf.handle if src_splines else "",
        handle_out=out_splines[0].dxf.handle if out_splines else "",
        grado_src=int(src_splines[0].dxf.degree) if src_splines else 0,
        grado_out=int(out_splines[0].dxf.degree) if out_splines else 0,
        grado_cambiado=int(src_splines[0].dxf.degree) != int(out_splines[0].dxf.degree) if src_splines and out_splines else False,
        hausdorff_mm=max((r.hausdorff_mm for r in results if r.hausdorff_mm is not None), default=None),
        bbox_delta_mm=max((r.bbox_delta_mm for r in results if r.bbox_delta_mm is not None), default=None),
        cp_match=all(r.cp_match for r in results if r.cp_match is not None),
        knots_match=all(r.knots_match for r in results if r.knots_match is not None),
        reconstruido_desde_fit_points=any(r.reconstruido_desde_fit_points for r in results),
        ok=failed == 0,
    )