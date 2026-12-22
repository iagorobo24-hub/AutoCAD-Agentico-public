"""Contrato neutral de salida de backends 3D.

Los runners específicos deben traducir su resultado a este esquema antes de cualquier
comparación. El evaluador no necesita importar ni conocer la API del motor CAD.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from enum import Enum
from typing import Any

from autocad_agentico.contracts.errors import CadError, CadErrorCode
from autocad_agentico.contracts.panel_model import Frame3D, Vec3


def _fail(message: str) -> CadError:
    return CadError(CadErrorCode.VALIDATION_FAILED, message)


def _strict(data: object, fields: set[str], label: str) -> dict[str, Any]:
    if not isinstance(data, dict):
        raise _fail(f"{label} debe ser un objeto")
    unknown = set(data) - fields
    missing = fields - set(data)
    if unknown:
        raise _fail(f"{label}: campos no permitidos: {sorted(unknown)}")
    if missing:
        raise _fail(f"{label}: faltan campos: {sorted(missing)}")
    return data


def _list(value: object, label: str) -> list[object]:
    if not isinstance(value, list):
        raise _fail(f"{label} debe ser una lista")
    return value


def _text(value: object, label: str) -> str:
    if not isinstance(value, str):
        raise _fail(f"{label} debe ser texto")
    return value


class GeometryQuality(str, Enum):
    VENDOR_EXACT = "vendor_exact"
    VENDOR_SIMPLIFIED = "vendor_simplified"
    PARAMETRIC_OWN = "parametric_own"
    BBOX_PLACEHOLDER = "bbox_placeholder"


@dataclass(frozen=True)
class BoundingBox3D:
    minimum: Vec3
    maximum: Vec3

    def validate(self) -> None:
        self.minimum.validate()
        self.maximum.validate()
        if (
            self.minimum.x > self.maximum.x
            or self.minimum.y > self.maximum.y
            or self.minimum.z > self.maximum.z
        ):
            raise _fail("bounding box 3D: mínimo mayor que máximo")

    def to_dict(self) -> dict[str, list[float]]:
        return {"min": self.minimum.to_list(), "max": self.maximum.to_list()}

    @classmethod
    def from_dict(cls, data: object) -> BoundingBox3D:
        raw = _strict(data, {"min", "max"}, "BoundingBox3D")
        box = cls(
            Vec3.from_value(raw["min"], "BoundingBox3D.min"),
            Vec3.from_value(raw["max"], "BoundingBox3D.max"),
        )
        box.validate()
        return box


@dataclass(frozen=True)
class NormalizedObject:
    object_id: str
    kind: str
    parent_id: str | None
    manufacturer: str | None
    reference: str | None
    frame: Frame3D
    bbox: BoundingBox3D | None
    relationships: tuple[str, ...] = field(default_factory=tuple)
    geometry_quality: GeometryQuality = GeometryQuality.BBOX_PLACEHOLDER

    def validate(self) -> None:
        if not isinstance(self.object_id, str) or not self.object_id:
            raise _fail("objeto normalizado sin object_id v?lido")
        if not isinstance(self.kind, str) or not self.kind:
            raise _fail("objeto normalizado sin kind v?lido")
        for label, value in (("parent_id", self.parent_id), ("manufacturer", self.manufacturer), ("reference", self.reference)):
            if value is not None and not isinstance(value, str):
                raise _fail(f"{self.object_id}: {label} debe ser texto o null")
        self.frame.validate()
        if not isinstance(self.bbox, BoundingBox3D):
            raise _fail(f"{self.object_id}: bbox global obligatoria")
        self.bbox.validate()
        if not isinstance(self.geometry_quality, GeometryQuality):
            raise _fail(f"{self.object_id}: calidad geométrica inválida")
        if len(self.relationships) != len(set(self.relationships)):
            raise _fail(f"{self.object_id}: relación normalizada repetida")
        if not all(isinstance(item, str) and item for item in self.relationships):
            raise _fail(f"{self.object_id}: relaciones normalizadas inválidas")

    def to_dict(self) -> dict[str, Any]:
        return {
            "object_id": self.object_id,
            "kind": self.kind,
            "parent_id": self.parent_id,
            "manufacturer": self.manufacturer,
            "reference": self.reference,
            "frame": self.frame.to_dict(),
            "bbox": self.bbox.to_dict() if self.bbox is not None else None,
            "relationships": list(self.relationships),
            "geometry_quality": self.geometry_quality.value,
        }


@dataclass(frozen=True)
class StepEvidence:
    present: bool
    importable: bool
    solid_count: int
    path: str | None = None

    @property
    def valid(self) -> bool:
        return self.present and self.importable and self.solid_count > 0

    def validate(self) -> None:
        if not isinstance(self.present, bool) or not isinstance(self.importable, bool):
            raise _fail("STEP evidence: present/importable deben ser booleanos")
        if isinstance(self.solid_count, bool) or not isinstance(self.solid_count, int) or self.solid_count < 0:
            raise _fail("STEP evidence: solid_count debe ser entero >= 0")
        if self.path is not None and not isinstance(self.path, str):
            raise _fail("STEP evidence: path debe ser texto o null")

    def to_dict(self) -> dict[str, Any]:
        return {
            "present": self.present,
            "importable": self.importable,
            "solid_count": self.solid_count,
            "path": self.path,
        }


@dataclass(frozen=True)
class NormalizedResult:
    schema_version: str
    backend: str
    objects: tuple[NormalizedObject, ...]
    step: StepEvidence

    def validate(self) -> None:
        if not isinstance(self.schema_version, str) or not self.schema_version:
            raise _fail("resultado normalizado sin schema_version v?lido")
        if not isinstance(self.backend, str) or not self.backend:
            raise _fail("resultado normalizado sin backend v?lido")
        ids = [obj.object_id for obj in self.objects]
        if len(ids) != len(set(ids)):
            raise _fail("resultado normalizado con ID repetido")
        for obj in self.objects:
            obj.validate()
        self.step.validate()

    def by_id(self) -> dict[str, NormalizedObject]:
        return {obj.object_id: obj for obj in self.objects}

    def to_dict(self) -> dict[str, Any]:
        return {
            "schema_version": self.schema_version,
            "backend": self.backend,
            "objects": [obj.to_dict() for obj in self.objects],
            "step": self.step.to_dict(),
        }


@dataclass(frozen=True)
class BackendRunResult:
    backend: str
    version: str
    commit: str | None
    configuration: tuple[tuple[str, str], ...]
    normalized_result: NormalizedResult
    native_model_path: str | None = None
    step_path: str | None = None
    render_paths: tuple[str, ...] = field(default_factory=tuple)
    logs: tuple[str, ...] = field(default_factory=tuple)
    elapsed_s: float = 0.0
    checks: tuple[str, ...] = field(default_factory=tuple)

    def validate(self) -> None:
        if not isinstance(self.backend, str) or not self.backend:
            raise _fail("BackendRunResult sin backend v?lido")
        if not isinstance(self.version, str) or not self.version:
            raise _fail("BackendRunResult sin version v?lida")
        if self.commit is not None and (not isinstance(self.commit, str) or not self.commit):
            raise _fail("BackendRunResult.commit debe ser texto no vac?o o null")
        if isinstance(self.elapsed_s, bool) or not isinstance(self.elapsed_s, (int, float)) or not math.isfinite(self.elapsed_s) or self.elapsed_s < 0:
            raise _fail("BackendRunResult.elapsed_s debe ser finito >= 0")
        if not all(
            isinstance(item, tuple)
            and len(item) == 2
            and all(isinstance(value, str) for value in item)
            for item in self.configuration
        ):
            raise _fail("BackendRunResult.configuration debe contener pares de textos")
        if len(dict(self.configuration)) != len(self.configuration):
            raise _fail("BackendRunResult.configuration contiene claves repetidas")
        if not all(isinstance(value, str) for value in (*self.render_paths, *self.logs, *self.checks)):
            raise _fail("BackendRunResult contiene rutas/logs/checks no textuales")
        self.normalized_result.validate()

    def to_dict(self) -> dict[str, Any]:
        self.validate()
        return {
            "backend": self.backend,
            "version": self.version,
            "commit": self.commit,
            "configuration": [[key, value] for key, value in self.configuration],
            "normalized_result": self.normalized_result.to_dict(),
            "native_model_path": self.native_model_path,
            "step_path": self.step_path,
            "render_paths": list(self.render_paths),
            "logs": list(self.logs),
            "elapsed_s": self.elapsed_s,
            "checks": list(self.checks),
        }


def _optional_text(value: object, label: str) -> str | None:
    if value is None:
        return None
    if not isinstance(value, str):
        raise _fail(f"{label} debe ser texto o null")
    return value


def _object_from_dict(data: object) -> NormalizedObject:
    fields = {
        "object_id",
        "kind",
        "parent_id",
        "manufacturer",
        "reference",
        "frame",
        "bbox",
        "relationships",
        "geometry_quality",
    }
    raw = _strict(data, fields, "NormalizedObject")
    relationships = _list(raw["relationships"], "NormalizedObject.relationships")
    if not all(isinstance(item, str) for item in relationships):
        raise _fail("NormalizedObject.relationships debe contener textos")
    try:
        quality = GeometryQuality(raw["geometry_quality"])
    except (TypeError, ValueError):
        raise _fail(f"calidad geométrica inválida {raw['geometry_quality']!r}") from None
    obj = NormalizedObject(
        object_id=_text(raw["object_id"], "NormalizedObject.object_id"),
        kind=_text(raw["kind"], "NormalizedObject.kind"),
        parent_id=_optional_text(raw["parent_id"], "NormalizedObject.parent_id"),
        manufacturer=_optional_text(raw["manufacturer"], "NormalizedObject.manufacturer"),
        reference=_optional_text(raw["reference"], "NormalizedObject.reference"),
        frame=Frame3D.from_dict(raw["frame"]),
        bbox=BoundingBox3D.from_dict(raw["bbox"]) if raw["bbox"] is not None else None,
        relationships=tuple(relationships),
        geometry_quality=quality,
    )
    obj.validate()
    return obj


def _step_from_dict(data: object) -> StepEvidence:
    fields = {"present", "importable", "solid_count", "path"}
    raw = _strict(data, fields, "StepEvidence")
    step = StepEvidence(
        present=raw["present"],
        importable=raw["importable"],
        solid_count=raw["solid_count"],
        path=_optional_text(raw["path"], "StepEvidence.path"),
    )
    step.validate()
    return step


def normalized_result_from_dict(data: object) -> NormalizedResult:
    fields = {"schema_version", "backend", "objects", "step"}
    raw = _strict(data, fields, "NormalizedResult")
    objects = tuple(_object_from_dict(item) for item in _list(raw["objects"], "objects"))
    result = NormalizedResult(
        schema_version=_text(raw["schema_version"], "schema_version"),
        backend=_text(raw["backend"], "backend"),
        objects=objects,
        step=_step_from_dict(raw["step"]),
    )
    result.validate()
    return result


__all__ = [
    "BackendRunResult",
    "BoundingBox3D",
    "GeometryQuality",
    "NormalizedObject",
    "NormalizedResult",
    "StepEvidence",
    "normalized_result_from_dict",
]