"""Modelo físico y semántico neutral de un cuadro eléctrico.

No depende de ningún motor CAD. Todas las coordenadas se expresan en milímetros y
los datos desconocidos permanecen explícitamente como ``None``.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from enum import Enum
from typing import Any

from autocad_agentico.contracts.errors import CadError, CadErrorCode

_TOL = 1e-6


def _fail(message: str) -> CadError:
    return CadError(CadErrorCode.VALIDATION_FAILED, message)


def _strict(data: object, allowed: set[str], required: set[str], label: str) -> dict[str, Any]:
    if not isinstance(data, dict):
        raise _fail(f"{label} debe ser un objeto")
    unknown = set(data) - allowed
    missing = required - set(data)
    if unknown:
        raise _fail(f"{label}: campos no permitidos: {sorted(unknown)}")
    if missing:
        raise _fail(f"{label}: faltan campos: {sorted(missing)}")
    return data


def _text(value: object, label: str) -> str:
    if not isinstance(value, str):
        raise _fail(f"{label} debe ser texto")
    return value


def _optional_text(value: object, label: str) -> str | None:
    if value is None:
        return None
    return _text(value, label)


def _number(value: object, label: str, *, optional: bool = False) -> float | None:
    if value is None and optional:
        return None
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise _fail(f"{label} debe ser un número")
    result = float(value)
    if not math.isfinite(result):
        raise _fail(f"{label} debe ser un número finito")
    return result


def _positive(value: float | None, label: str, *, optional: bool = False) -> None:
    if value is None and optional:
        return
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise _fail(f"{label} debe ser un número positivo")
    if not math.isfinite(float(value)) or float(value) <= 0:
        raise _fail(f"{label} debe ser un número positivo")


def _list(value: object, label: str) -> list[object]:
    if not isinstance(value, list):
        raise _fail(f"{label} debe ser una lista")
    return value


@dataclass(frozen=True)
class Vec3:
    x: float
    y: float
    z: float

    def validate(self) -> None:
        values = (self.x, self.y, self.z)
        if any(isinstance(value, bool) or not isinstance(value, (int, float)) for value in values):
            raise _fail("vector 3D debe contener números")
        if not all(math.isfinite(float(value)) for value in values):
            raise _fail("vector 3D con valor no finito")

    def to_list(self) -> list[float]:
        self.validate()
        return [float(self.x), float(self.y), float(self.z)]

    @classmethod
    def from_value(cls, value: object, label: str = "vector") -> Vec3:
        if not isinstance(value, (list, tuple)) or len(value) != 3:
            raise _fail(f"{label} debe tener tres coordenadas")
        if any(isinstance(v, bool) or not isinstance(v, (int, float)) for v in value):
            raise _fail(f"{label} debe contener números")
        result = cls(float(value[0]), float(value[1]), float(value[2]))
        result.validate()
        return result


@dataclass(frozen=True)
class Frame3D:
    origin: Vec3
    x_axis: Vec3
    y_axis: Vec3
    z_axis: Vec3

    def validate(self, tolerance: float = _TOL) -> None:
        for vector in (self.origin, self.x_axis, self.y_axis, self.z_axis):
            vector.validate()
        axes = (self.x_axis, self.y_axis, self.z_axis)
        norms = [math.sqrt(v.x * v.x + v.y * v.y + v.z * v.z) for v in axes]
        if any(abs(norm - 1.0) > tolerance for norm in norms):
            raise _fail("frame 3D: los ejes deben ser unitarios")
        dots = (
            self.x_axis.x * self.y_axis.x + self.x_axis.y * self.y_axis.y + self.x_axis.z * self.y_axis.z,
            self.x_axis.x * self.z_axis.x + self.x_axis.y * self.z_axis.y + self.x_axis.z * self.z_axis.z,
            self.y_axis.x * self.z_axis.x + self.y_axis.y * self.z_axis.y + self.y_axis.z * self.z_axis.z,
        )
        if any(abs(dot) > tolerance for dot in dots):
            raise _fail("frame 3D: los ejes deben ser ortogonales")
        cross = Vec3(
            self.x_axis.y * self.y_axis.z - self.x_axis.z * self.y_axis.y,
            self.x_axis.z * self.y_axis.x - self.x_axis.x * self.y_axis.z,
            self.x_axis.x * self.y_axis.y - self.x_axis.y * self.y_axis.x,
        )
        if max(
            abs(cross.x - self.z_axis.x),
            abs(cross.y - self.z_axis.y),
            abs(cross.z - self.z_axis.z),
        ) > tolerance:
            raise _fail("frame 3D: el sistema de ejes debe ser dextrógiro")

    def to_dict(self) -> dict[str, list[float]]:
        self.validate()
        return {
            "origin": self.origin.to_list(),
            "x_axis": self.x_axis.to_list(),
            "y_axis": self.y_axis.to_list(),
            "z_axis": self.z_axis.to_list(),
        }

    @classmethod
    def from_dict(cls, data: object) -> Frame3D:
        fields = {"origin", "x_axis", "y_axis", "z_axis"}
        raw = _strict(data, fields, fields, "frame")
        result = cls(
            Vec3.from_value(raw["origin"], "frame.origin"),
            Vec3.from_value(raw["x_axis"], "frame.x_axis"),
            Vec3.from_value(raw["y_axis"], "frame.y_axis"),
            Vec3.from_value(raw["z_axis"], "frame.z_axis"),
        )
        result.validate()
        return result


class EvidenceState(str, Enum):
    CONFIRMED = "confirmed"
    OBSERVED = "observed"
    INFERRED = "inferred"
    PLACEHOLDER = "placeholder"


@dataclass(frozen=True)
class SourceEvidence:
    source_id: str
    kind: str
    locator: str
    sha256: str | None = None
    evidence_state: EvidenceState = EvidenceState.OBSERVED


@dataclass(frozen=True)
class EnclosureSection:
    enclosure_id: str
    reference: str
    width_mm: float | None
    height_mm: float | None
    depth_mm: float | None
    frame: Frame3D
    manufacturer: str | None = None


@dataclass(frozen=True)
class MountingSurface:
    surface_id: str
    surface_type: str
    enclosure_id: str
    width_mm: float
    height_mm: float
    frame: Frame3D | None
    thickness_mm: float | None = None


@dataclass(frozen=True)
class Rail:
    rail_id: str
    surface_id: str
    length_mm: float
    frame: Frame3D
    mounting_interface: str


@dataclass(frozen=True)
class WireDuct:
    duct_id: str
    surface_id: str
    width_mm: float
    length_mm: float
    frame: Frame3D
    height_mm: float | None = None
    reference: str | None = None


@dataclass(frozen=True)
class ExclusionZone:
    zone_id: str
    surface_id: str
    x0_mm: float
    y0_mm: float
    x1_mm: float
    y1_mm: float
    evidence_state: EvidenceState = EvidenceState.INFERRED


@dataclass(frozen=True)
class ComponentOccurrence:
    tag: str
    manufacturer: str
    reference: str
    surface_id: str
    frame: Frame3D
    mounting_kind: str
    mounted_on_id: str | None = None
    category: str | None = None
    group: str | None = None
    asset_representation_id: str | None = None
    evidence_state: EvidenceState = EvidenceState.INFERRED


@dataclass(frozen=True)
class DoorCutout:
    tag: str
    surface_id: str
    center_mm: Vec3
    diameter_mm: float
    description: str = ""
    evidence_state: EvidenceState = EvidenceState.CONFIRMED


@dataclass(frozen=True)
class Relationship:
    relationship_type: str
    source_id: str
    target_id: str
    evidence_state: EvidenceState = EvidenceState.OBSERVED
    source_evidence_id: str | None = None


@dataclass(frozen=True)
class PanelProject:
    project_id: str
    revision: str
    units: str = "mm"
    sources: tuple[SourceEvidence, ...] = field(default_factory=tuple)
    enclosures: tuple[EnclosureSection, ...] = field(default_factory=tuple)
    surfaces: tuple[MountingSurface, ...] = field(default_factory=tuple)
    rails: tuple[Rail, ...] = field(default_factory=tuple)
    ducts: tuple[WireDuct, ...] = field(default_factory=tuple)
    exclusions: tuple[ExclusionZone, ...] = field(default_factory=tuple)
    components: tuple[ComponentOccurrence, ...] = field(default_factory=tuple)
    door_cutouts: tuple[DoorCutout, ...] = field(default_factory=tuple)
    relationships: tuple[Relationship, ...] = field(default_factory=tuple)
    functional_groups: tuple[str, ...] = field(default_factory=tuple)

    def validate(self) -> None:
        if not isinstance(self.project_id, str) or not self.project_id:
            raise _fail("PanelProject.project_id debe ser texto no vacío")
        if not isinstance(self.revision, str) or not self.revision:
            raise _fail("PanelProject.revision debe ser texto no vacío")
        if self.units != "mm":
            raise _fail("PanelProject debe estar normalizado a mm")

        source_ids = [source.source_id for source in self.sources]
        if len(source_ids) != len(set(source_ids)):
            raise _fail("source_id repetido")
        for source in self.sources:
            if not all(isinstance(value, str) and value for value in (source.source_id, source.kind, source.locator)):
                raise _fail("source evidence incompleta")
            if source.sha256 is not None and not isinstance(source.sha256, str):
                raise _fail("source evidence sha256 inválido")
            if not isinstance(source.evidence_state, EvidenceState):
                raise _fail("source evidence con estado inválido")

        structural = [
            *(item.enclosure_id for item in self.enclosures),
            *(item.surface_id for item in self.surfaces),
            *(item.rail_id for item in self.rails),
            *(item.duct_id for item in self.ducts),
            *(item.zone_id for item in self.exclusions),
        ]
        if len(structural) != len(set(structural)):
            raise _fail("ID estructural repetido")

        enclosure_ids = {item.enclosure_id for item in self.enclosures}
        surface_ids = {item.surface_id for item in self.surfaces}
        rail_ids = {item.rail_id for item in self.rails}
        duct_ids = {item.duct_id for item in self.ducts}

        for enclosure in self.enclosures:
            if not isinstance(enclosure.enclosure_id, str) or not enclosure.enclosure_id:
                raise _fail("enclosure sin id")
            if not isinstance(enclosure.reference, str) or not enclosure.reference:
                raise _fail("enclosure sin referencia")
            if enclosure.manufacturer is not None and not isinstance(enclosure.manufacturer, str):
                raise _fail(f"{enclosure.enclosure_id}: fabricante inválido")
            _positive(enclosure.width_mm, f"{enclosure.enclosure_id}.width_mm", optional=True)
            _positive(enclosure.height_mm, f"{enclosure.enclosure_id}.height_mm", optional=True)
            _positive(enclosure.depth_mm, f"{enclosure.enclosure_id}.depth_mm", optional=True)
            enclosure.frame.validate()

        surface_by_id = {surface.surface_id: surface for surface in self.surfaces}
        for surface in self.surfaces:
            if surface.enclosure_id not in enclosure_ids:
                raise _fail(f"superficie {surface.surface_id}: enclosure inexistente {surface.enclosure_id!r}")
            if not isinstance(surface.surface_type, str) or not surface.surface_type:
                raise _fail(f"superficie {surface.surface_id}: tipo vacío")
            _positive(surface.width_mm, f"{surface.surface_id}.width_mm")
            _positive(surface.height_mm, f"{surface.surface_id}.height_mm")
            _positive(surface.thickness_mm, f"{surface.surface_id}.thickness_mm", optional=True)
            if surface.frame is not None:
                surface.frame.validate()

        for rail in self.rails:
            if rail.surface_id not in surface_ids:
                raise _fail(f"carril {rail.rail_id}: superficie inexistente {rail.surface_id!r}")
            _positive(rail.length_mm, f"{rail.rail_id}.length_mm")
            if not isinstance(rail.mounting_interface, str) or not rail.mounting_interface:
                raise _fail(f"carril {rail.rail_id}: interfaz de montaje vacía")
            rail.frame.validate()

        for duct in self.ducts:
            if duct.surface_id not in surface_ids:
                raise _fail(f"canaleta {duct.duct_id}: superficie inexistente {duct.surface_id!r}")
            _positive(duct.width_mm, f"{duct.duct_id}.width_mm")
            _positive(duct.length_mm, f"{duct.duct_id}.length_mm")
            _positive(duct.height_mm, f"{duct.duct_id}.height_mm", optional=True)
            if duct.reference is not None and not isinstance(duct.reference, str):
                raise _fail(f"canaleta {duct.duct_id}: referencia inválida")
            duct.frame.validate()

        for zone in self.exclusions:
            surface = surface_by_id.get(zone.surface_id)
            if surface is None:
                raise _fail(f"exclusión {zone.zone_id}: superficie inexistente {zone.surface_id!r}")
            coords = (zone.x0_mm, zone.y0_mm, zone.x1_mm, zone.y1_mm)
            if any(isinstance(v, bool) or not isinstance(v, (int, float)) for v in coords):
                raise _fail(f"exclusión {zone.zone_id}: coordenadas inválidas")
            if not all(math.isfinite(float(v)) for v in coords):
                raise _fail(f"exclusión {zone.zone_id}: coordenadas no finitas")
            if zone.x1_mm <= zone.x0_mm or zone.y1_mm <= zone.y0_mm:
                raise _fail(f"exclusión {zone.zone_id}: rectángulo sin área")
            if (
                zone.x0_mm < 0
                or zone.y0_mm < 0
                or zone.x1_mm > surface.width_mm
                or zone.y1_mm > surface.height_mm
            ):
                raise _fail(f"exclusión {zone.zone_id} fuera de la superficie {surface.surface_id}")
            if not isinstance(zone.evidence_state, EvidenceState):
                raise _fail(f"exclusión {zone.zone_id}: estado de evidencia inválido")

        tags = [component.tag for component in self.components] + [cutout.tag for cutout in self.door_cutouts]
        if len(tags) != len(set(tags)):
            raise _fail("TAG repetido entre componentes/cutouts")
        mounting_targets = surface_ids | rail_ids | duct_ids
        for component in self.components:
            if not all(
                isinstance(value, str) and value
                for value in (component.tag, component.manufacturer, component.reference, component.surface_id)
            ):
                raise _fail("componente sin TAG/fabricante/referencia/superficie")
            if component.surface_id not in surface_ids:
                raise _fail(f"{component.tag}: superficie inexistente {component.surface_id!r}")
            if component.mounted_on_id is not None and component.mounted_on_id not in mounting_targets:
                raise _fail(f"{component.tag}: mounted_on inexistente {component.mounted_on_id!r}")
            if component.mounted_on_id in rail_ids:
                mounted_rail = next(rail for rail in self.rails if rail.rail_id == component.mounted_on_id)
                if mounted_rail.surface_id != component.surface_id:
                    raise _fail(
                        f"{component.tag}: el carril y el componente deben pertenecer a la misma superficie"
                    )
            if not isinstance(component.mounting_kind, str) or not component.mounting_kind:
                raise _fail(f"{component.tag}: mounting_kind vacío")
            for label, value in (
                ("category", component.category),
                ("group", component.group),
                ("asset_representation_id", component.asset_representation_id),
            ):
                if value is not None and not isinstance(value, str):
                    raise _fail(f"{component.tag}: {label} inválido")
            if not isinstance(component.evidence_state, EvidenceState):
                raise _fail(f"{component.tag}: estado de evidencia inválido")
            component.frame.validate()

        for cutout in self.door_cutouts:
            surface = surface_by_id.get(cutout.surface_id)
            if surface is None:
                raise _fail(f"{cutout.tag}: superficie inexistente {cutout.surface_id!r}")
            if surface.surface_type != "door":
                raise _fail(f"{cutout.tag}: un cutout debe pertenecer a una superficie door")
            cutout.center_mm.validate()
            _positive(cutout.diameter_mm, f"{cutout.tag}.diameter_mm")
            radius = cutout.diameter_mm / 2.0
            if (
                cutout.center_mm.x - radius < 0
                or cutout.center_mm.y - radius < 0
                or cutout.center_mm.x + radius > surface.width_mm
                or cutout.center_mm.y + radius > surface.height_mm
            ):
                raise _fail(f"cutout {cutout.tag} fuera de la superficie {surface.surface_id}")
            if not isinstance(cutout.description, str):
                raise _fail(f"{cutout.tag}: descripción inválida")
            if not isinstance(cutout.evidence_state, EvidenceState):
                raise _fail(f"{cutout.tag}: estado de evidencia inválido")

        if len(self.functional_groups) != len(set(self.functional_groups)):
            raise _fail("grupo funcional repetido")
        if not all(isinstance(group, str) and group for group in self.functional_groups):
            raise _fail("grupo funcional inválido")
        endpoint_ids = set(structural) | set(tags)
        if endpoint_ids & set(self.functional_groups):
            raise _fail("grupo funcional colisiona con otro identificador")

        endpoints = endpoint_ids | set(self.functional_groups)
        for relationship in self.relationships:
            if relationship.source_id not in endpoints or relationship.target_id not in endpoints:
                raise _fail(
                    "relación con endpoint inexistente: "
                    f"{relationship.source_id!r}->{relationship.target_id!r}"
                )
            if relationship.source_evidence_id is not None and relationship.source_evidence_id not in source_ids:
                raise _fail(f"relación con source evidence inexistente {relationship.source_evidence_id!r}")
            if not isinstance(relationship.relationship_type, str) or not relationship.relationship_type:
                raise _fail("relación sin tipo")
            if not isinstance(relationship.evidence_state, EvidenceState):
                raise _fail("relación con estado de evidencia inválido")

    def to_dict(self) -> dict[str, Any]:
        self.validate()
        return {
            "project_id": self.project_id,
            "revision": self.revision,
            "units": self.units,
            "sources": [_source_to_dict(item) for item in self.sources],
            "enclosures": [_enclosure_to_dict(item) for item in self.enclosures],
            "surfaces": [_surface_to_dict(item) for item in self.surfaces],
            "rails": [_rail_to_dict(item) for item in self.rails],
            "ducts": [_duct_to_dict(item) for item in self.ducts],
            "exclusions": [_exclusion_to_dict(item) for item in self.exclusions],
            "components": [_component_to_dict(item) for item in self.components],
            "door_cutouts": [_cutout_to_dict(item) for item in self.door_cutouts],
            "relationships": [_relationship_to_dict(item) for item in self.relationships],
            "functional_groups": list(self.functional_groups),
        }


def _state(value: object, label: str) -> EvidenceState:
    if not isinstance(value, str):
        raise _fail(f"{label}: estado de evidencia debe ser texto")
    try:
        return EvidenceState(value)
    except ValueError:
        raise _fail(f"{label}: estado de evidencia inválido {value!r}") from None


def _source_to_dict(item: SourceEvidence) -> dict[str, Any]:
    return {
        "source_id": item.source_id,
        "kind": item.kind,
        "locator": item.locator,
        "sha256": item.sha256,
        "evidence_state": item.evidence_state.value,
    }


def _enclosure_to_dict(item: EnclosureSection) -> dict[str, Any]:
    return {
        "enclosure_id": item.enclosure_id,
        "reference": item.reference,
        "width_mm": item.width_mm,
        "height_mm": item.height_mm,
        "depth_mm": item.depth_mm,
        "frame": item.frame.to_dict(),
        "manufacturer": item.manufacturer,
    }


def _surface_to_dict(item: MountingSurface) -> dict[str, Any]:
    return {
        "surface_id": item.surface_id,
        "surface_type": item.surface_type,
        "enclosure_id": item.enclosure_id,
        "width_mm": item.width_mm,
        "height_mm": item.height_mm,
        "frame": item.frame.to_dict() if item.frame is not None else None,
        "thickness_mm": item.thickness_mm,
    }


def _rail_to_dict(item: Rail) -> dict[str, Any]:
    return {
        "rail_id": item.rail_id,
        "surface_id": item.surface_id,
        "length_mm": item.length_mm,
        "frame": item.frame.to_dict(),
        "mounting_interface": item.mounting_interface,
    }


def _duct_to_dict(item: WireDuct) -> dict[str, Any]:
    return {
        "duct_id": item.duct_id,
        "surface_id": item.surface_id,
        "width_mm": item.width_mm,
        "length_mm": item.length_mm,
        "frame": item.frame.to_dict(),
        "height_mm": item.height_mm,
        "reference": item.reference,
    }


def _exclusion_to_dict(item: ExclusionZone) -> dict[str, Any]:
    return {
        "zone_id": item.zone_id,
        "surface_id": item.surface_id,
        "x0_mm": item.x0_mm,
        "y0_mm": item.y0_mm,
        "x1_mm": item.x1_mm,
        "y1_mm": item.y1_mm,
        "evidence_state": item.evidence_state.value,
    }


def _component_to_dict(item: ComponentOccurrence) -> dict[str, Any]:
    return {
        "tag": item.tag,
        "manufacturer": item.manufacturer,
        "reference": item.reference,
        "surface_id": item.surface_id,
        "frame": item.frame.to_dict(),
        "mounting_kind": item.mounting_kind,
        "mounted_on_id": item.mounted_on_id,
        "category": item.category,
        "group": item.group,
        "asset_representation_id": item.asset_representation_id,
        "evidence_state": item.evidence_state.value,
    }


def _cutout_to_dict(item: DoorCutout) -> dict[str, Any]:
    return {
        "tag": item.tag,
        "surface_id": item.surface_id,
        "center_mm": item.center_mm.to_list(),
        "diameter_mm": item.diameter_mm,
        "description": item.description,
        "evidence_state": item.evidence_state.value,
    }


def _relationship_to_dict(item: Relationship) -> dict[str, Any]:
    return {
        "relationship_type": item.relationship_type,
        "source_id": item.source_id,
        "target_id": item.target_id,
        "evidence_state": item.evidence_state.value,
        "source_evidence_id": item.source_evidence_id,
    }


def panel_project_from_dict(data: object) -> PanelProject:
    fields = {
        "project_id",
        "revision",
        "units",
        "sources",
        "enclosures",
        "surfaces",
        "rails",
        "ducts",
        "exclusions",
        "components",
        "door_cutouts",
        "relationships",
        "functional_groups",
    }
    raw = _strict(data, fields, fields, "PanelProject")
    groups = _list(raw["functional_groups"], "functional_groups")
    if not all(isinstance(group, str) for group in groups):
        raise _fail("functional_groups debe contener textos")
    project = PanelProject(
        project_id=_text(raw["project_id"], "project_id"),
        revision=_text(raw["revision"], "revision"),
        units=_text(raw["units"], "units"),
        sources=tuple(_source_from_dict(item) for item in _list(raw["sources"], "sources")),
        enclosures=tuple(_enclosure_from_dict(item) for item in _list(raw["enclosures"], "enclosures")),
        surfaces=tuple(_surface_from_dict(item) for item in _list(raw["surfaces"], "surfaces")),
        rails=tuple(_rail_from_dict(item) for item in _list(raw["rails"], "rails")),
        ducts=tuple(_duct_from_dict(item) for item in _list(raw["ducts"], "ducts")),
        exclusions=tuple(_exclusion_from_dict(item) for item in _list(raw["exclusions"], "exclusions")),
        components=tuple(_component_from_dict(item) for item in _list(raw["components"], "components")),
        door_cutouts=tuple(_cutout_from_dict(item) for item in _list(raw["door_cutouts"], "door_cutouts")),
        relationships=tuple(
            _relationship_from_dict(item) for item in _list(raw["relationships"], "relationships")
        ),
        functional_groups=tuple(groups),
    )
    project.validate()
    return project


def _source_from_dict(data: object) -> SourceEvidence:
    fields = {"source_id", "kind", "locator", "sha256", "evidence_state"}
    raw = _strict(data, fields, fields, "SourceEvidence")
    return SourceEvidence(
        _text(raw["source_id"], "SourceEvidence.source_id"),
        _text(raw["kind"], "SourceEvidence.kind"),
        _text(raw["locator"], "SourceEvidence.locator"),
        _optional_text(raw["sha256"], "SourceEvidence.sha256"),
        _state(raw["evidence_state"], "SourceEvidence"),
    )


def _enclosure_from_dict(data: object) -> EnclosureSection:
    fields = {
        "enclosure_id",
        "reference",
        "width_mm",
        "height_mm",
        "depth_mm",
        "frame",
        "manufacturer",
    }
    raw = _strict(data, fields, fields, "EnclosureSection")
    return EnclosureSection(
        _text(raw["enclosure_id"], "EnclosureSection.enclosure_id"),
        _text(raw["reference"], "EnclosureSection.reference"),
        _number(raw["width_mm"], "width_mm", optional=True),
        _number(raw["height_mm"], "height_mm", optional=True),
        _number(raw["depth_mm"], "depth_mm", optional=True),
        Frame3D.from_dict(raw["frame"]),
        _optional_text(raw["manufacturer"], "EnclosureSection.manufacturer"),
    )


def _surface_from_dict(data: object) -> MountingSurface:
    fields = {
        "surface_id",
        "surface_type",
        "enclosure_id",
        "width_mm",
        "height_mm",
        "frame",
        "thickness_mm",
    }
    raw = _strict(data, fields, fields, "MountingSurface")
    return MountingSurface(
        _text(raw["surface_id"], "MountingSurface.surface_id"),
        _text(raw["surface_type"], "MountingSurface.surface_type"),
        _text(raw["enclosure_id"], "MountingSurface.enclosure_id"),
        _required_number(raw["width_mm"], "MountingSurface.width_mm"),
        _required_number(raw["height_mm"], "MountingSurface.height_mm"),
        None if raw["frame"] is None else Frame3D.from_dict(raw["frame"]),
        _number(raw["thickness_mm"], "MountingSurface.thickness_mm", optional=True),
    )


def _required_number(value: object, label: str) -> float:
    result = _number(value, label)
    assert result is not None
    return result


def _rail_from_dict(data: object) -> Rail:
    fields = {"rail_id", "surface_id", "length_mm", "frame", "mounting_interface"}
    raw = _strict(data, fields, fields, "Rail")
    return Rail(
        _text(raw["rail_id"], "Rail.rail_id"),
        _text(raw["surface_id"], "Rail.surface_id"),
        _required_number(raw["length_mm"], "Rail.length_mm"),
        Frame3D.from_dict(raw["frame"]),
        _text(raw["mounting_interface"], "Rail.mounting_interface"),
    )


def _duct_from_dict(data: object) -> WireDuct:
    fields = {"duct_id", "surface_id", "width_mm", "length_mm", "frame", "height_mm", "reference"}
    raw = _strict(data, fields, fields, "WireDuct")
    return WireDuct(
        _text(raw["duct_id"], "WireDuct.duct_id"),
        _text(raw["surface_id"], "WireDuct.surface_id"),
        _required_number(raw["width_mm"], "WireDuct.width_mm"),
        _required_number(raw["length_mm"], "WireDuct.length_mm"),
        Frame3D.from_dict(raw["frame"]),
        _number(raw["height_mm"], "WireDuct.height_mm", optional=True),
        _optional_text(raw["reference"], "WireDuct.reference"),
    )


def _exclusion_from_dict(data: object) -> ExclusionZone:
    fields = {"zone_id", "surface_id", "x0_mm", "y0_mm", "x1_mm", "y1_mm", "evidence_state"}
    raw = _strict(data, fields, fields, "ExclusionZone")
    return ExclusionZone(
        _text(raw["zone_id"], "ExclusionZone.zone_id"),
        _text(raw["surface_id"], "ExclusionZone.surface_id"),
        _required_number(raw["x0_mm"], "ExclusionZone.x0_mm"),
        _required_number(raw["y0_mm"], "ExclusionZone.y0_mm"),
        _required_number(raw["x1_mm"], "ExclusionZone.x1_mm"),
        _required_number(raw["y1_mm"], "ExclusionZone.y1_mm"),
        _state(raw["evidence_state"], "ExclusionZone"),
    )


def _component_from_dict(data: object) -> ComponentOccurrence:
    fields = {
        "tag",
        "manufacturer",
        "reference",
        "surface_id",
        "frame",
        "mounting_kind",
        "mounted_on_id",
        "category",
        "group",
        "asset_representation_id",
        "evidence_state",
    }
    raw = _strict(data, fields, fields, "ComponentOccurrence")
    return ComponentOccurrence(
        tag=_text(raw["tag"], "ComponentOccurrence.tag"),
        manufacturer=_text(raw["manufacturer"], "ComponentOccurrence.manufacturer"),
        reference=_text(raw["reference"], "ComponentOccurrence.reference"),
        surface_id=_text(raw["surface_id"], "ComponentOccurrence.surface_id"),
        frame=Frame3D.from_dict(raw["frame"]),
        mounting_kind=_text(raw["mounting_kind"], "ComponentOccurrence.mounting_kind"),
        mounted_on_id=_optional_text(raw["mounted_on_id"], "ComponentOccurrence.mounted_on_id"),
        category=_optional_text(raw["category"], "ComponentOccurrence.category"),
        group=_optional_text(raw["group"], "ComponentOccurrence.group"),
        asset_representation_id=_optional_text(
            raw["asset_representation_id"], "ComponentOccurrence.asset_representation_id"
        ),
        evidence_state=_state(raw["evidence_state"], "ComponentOccurrence"),
    )


def _cutout_from_dict(data: object) -> DoorCutout:
    fields = {"tag", "surface_id", "center_mm", "diameter_mm", "description", "evidence_state"}
    raw = _strict(data, fields, fields, "DoorCutout")
    return DoorCutout(
        _text(raw["tag"], "DoorCutout.tag"),
        _text(raw["surface_id"], "DoorCutout.surface_id"),
        Vec3.from_value(raw["center_mm"], "DoorCutout.center_mm"),
        _required_number(raw["diameter_mm"], "DoorCutout.diameter_mm"),
        _text(raw["description"], "DoorCutout.description"),
        _state(raw["evidence_state"], "DoorCutout"),
    )


def _relationship_from_dict(data: object) -> Relationship:
    fields = {
        "relationship_type",
        "source_id",
        "target_id",
        "evidence_state",
        "source_evidence_id",
    }
    raw = _strict(data, fields, fields, "Relationship")
    return Relationship(
        _text(raw["relationship_type"], "Relationship.relationship_type"),
        _text(raw["source_id"], "Relationship.source_id"),
        _text(raw["target_id"], "Relationship.target_id"),
        _state(raw["evidence_state"], "Relationship"),
        _optional_text(raw["source_evidence_id"], "Relationship.source_evidence_id"),
    )


__all__ = [
    "ComponentOccurrence",
    "DoorCutout",
    "EnclosureSection",
    "EvidenceState",
    "ExclusionZone",
    "Frame3D",
    "MountingSurface",
    "PanelProject",
    "Rail",
    "Relationship",
    "SourceEvidence",
    "Vec3",
    "WireDuct",
    "panel_project_from_dict",
]