"""Contrato CadAdapter (ADR-001 de docs/ARQUITECTURA.md).

Cada backend declara sus capacidades; la interfaz no finje soportar
operaciones que un backend no puede hacer. Un método no soportado
lanza CadError(CAPABILITY_UNSUPPORTED).
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from pathlib import Path
from typing import TYPE_CHECKING, Any

from autocad_agentico.contracts.errors import CadError, CadErrorCode

if TYPE_CHECKING:
    from autocad_agentico.contracts.operations import Plan
    from autocad_agentico.contracts.results import PlanResult


@dataclass(frozen=True)
class CadCapabilities:
    """Capacidades declaradas de un backend (ADR-001)."""

    read_dwg: bool = False
    read_dxf: bool = False
    edit_live: bool = False
    edit_copy: bool = False  # aplica planes sobre una copia y guarda un fichero nuevo
    blocks: bool = False
    dimensions: bool = False
    texts: bool = False  # modificación de entidades TEXT/MTEXT/LINE/LWPOLYLINE existentes
    lines: bool = False  # modificación de entidades LINE existentes
    polylines: bool = False  # modificación de entidades LWPOLYLINE existentes
    save_dwg: bool = False
    plot: bool = False
    rollback: bool = False
    export_dxf: bool = False  # exportación nativa para inspección; no acredita equivalencia
    import_blocks: bool = False  # únicamente backend con definiciones resueltas por autoridad interna
    layout_frames: bool = False  # generic Plan, not separate Bridge API
    page_setup: bool = False
    layout_rectangular_frame: bool = False  # handle-bound planar isolated edge resize
    layout_uniform_frame: bool = False  # planar handle-bound proportional frames
    layout_pdf_setup: bool = False  # restricted native PDF configuration
    layout_pdf_media: bool = False  # explicit certified full-bleed ISO PDF subset
    layout_page_rotation: bool = False  # existing PDF media, fit checked
    xdata: bool = False  # actualización localizada de XDATA en entidades existentes


@dataclass(frozen=True)
class DocumentRef:
    """Identidad de documento: ruta + hash en el momento de abrirlo."""

    path: Path
    sha256: str | None = None  # hash calculado al abrir; sin él no hay verificación


@dataclass(frozen=True)
class DocumentInfo:
    """Lectura estructural común a todos los backends (ADR-003 `inspect_document`).

    Cada entidad es un dict con `handle`, `type`, `layer` y, según el tipo:
    LWPOLYLINE: `points`, `closed`; TEXT/MTEXT: `text`, `insert`, `height`;
    INSERT: `name`, `insert`, `rotation`, `scale`, `attribs`; DIMENSION: `measurement`.
    TEXT y DIMENSION llevan además `style` (estilo de texto / de cota).

    `resources` (puede estar vacío si el backend no lo lee): `xrefs` = [{name, path, found}],
    `text_styles` = [{name, font, found}], `dimstyles` = [nombre]. `found` es True/False, o None
    si el backend no puede saberlo (p. ej. fuentes TrueType o el DXF sin AutoCAD).
    """

    insunits: int | None
    layers: dict[str, int]
    blocks: list[str]
    entities: list[dict[str, Any]]
    resources: dict[str, Any] = field(default_factory=dict)


class CadAdapter(ABC):
    """Interfaz común de backends CAD (COM, LISP IPC, offline DXF)."""

    # Puede tardar minutos (proceso o sesión de AutoCAD): el servidor MCP lo ejecuta como trabajo (ADR-013).
    long_running: bool = False

    @abstractmethod
    def capabilities(self) -> CadCapabilities:
        """Declara lo que este backend puede hacer. Nunca miente."""

    @abstractmethod
    def open_document(self, path: Path, read_only: bool = True) -> DocumentRef:
        """Abre una copia local y devuelve su identidad (ruta + hash)."""

    @abstractmethod
    def query_entities(self, doc: DocumentRef, layer: str | None = None) -> list[dict[str, Any]]:
        """Consulta entidades (solo lectura, con handle)."""

    def inspect_document(self, doc: DocumentRef) -> DocumentInfo:
        """Lee unidades, capas, bloques y entidades del modelo (solo lectura)."""
        raise CadError(CadErrorCode.CAPABILITY_UNSUPPORTED, f"{type(self).__name__} no inspecciona documentos")

    def apply_plan(self, doc: DocumentRef, plan: Plan, output: Path) -> PlanResult:
        """Aplica un plan validado sobre una COPIA y guarda `output` (fichero nuevo)."""
        raise CadError(CadErrorCode.CAPABILITY_UNSUPPORTED, f"{type(self).__name__} no aplica planes")

    def name(self) -> str:
        return type(self).__name__

    def export_dxf(self, doc: DocumentRef, output: Path) -> Path:
        """Exporta sobre copia local; nunca sustituye al documento ni cambia de backend."""
        raise CadError(CadErrorCode.CAPABILITY_UNSUPPORTED, f"{self.name()} no exporta DXF")

    def verification_checks(self, plan, base: DocumentRef, output: DocumentRef) -> list:
        """Controles adicionales del backend antes de publicar, también en reconciliación."""
        return []

    @abstractmethod
    def save_as(self, doc: DocumentRef, path: Path) -> DocumentRef:
        """Guarda a un fichero NUEVO; nunca sobrescribe el original."""

    @abstractmethod
    def plot_pdf(self, doc: DocumentRef, output: Path) -> Path:
        """Trazado a PDF con los recursos del puesto (CTB/plotter)."""
