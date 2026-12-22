"""Contratos de la Publicación Profesional (CB-AI-10).

Define los estados, puertas y manifiestos para la publicación de
documentos eléctricos profesionales.

Nada de lo que vive aquí declara que un documento esté "aprobado" ni
"liberado a fabricación": esa decisión corresponde a una persona.
"""

from __future__ import annotations

from dataclasses import dataclass
from enum import Enum
from typing import Any


class EstadoPublicacion(str, Enum):
    """Estado de una publicación profesional."""

    PENDIENTE = "pendiente"      # Preparada pero no ejecutada
    EN_PROGRESO = "en_progreso"  # Ejecutándose
    COMPLETADA = "completada"    # Ejecutada y verificada
    BLOQUEADA = "bloqueada"      # Bloqueada por la puerta de publicación
    RECHAZADA = "rechazada"      # Rechazada por defectos críticos


class TipoRecursoTrazado(str, Enum):
    """Tipos de recursos de trazado."""

    CTB = "ctb"      # Plot style table
    STB = "stb"      # Named plot style table
    PC3 = "pc3"      # Plotter configuration
    PMP = "pmp"      # Plotter model parameters
    SHX = "shx"      # Shape font
    TTF = "ttf"      # TrueType font
    OTF = "otf"      # OpenType font
    TTC = "ttc"      # TrueType collection


class TipoDocumentoDossier(str, Enum):
    """Tipos de documento en un dosier profesional."""

    ESQUEMA = "esquema"      # Dibujo eléctrico
    INFORME = "informe"      # Informe técnico o de auditoría
    LISTADO = "listado"      # Listado de materiales/BOM
    EVIDENCIA = "evidencia"  # Evidencia auxiliar


@dataclass(frozen=True)
class RecursoTrazado:
    """Un recurso de trazado (CTB, PC3, SHX, etc.)."""

    nombre: str
    tipo: TipoRecursoTrazado
    sha256: str
    ruta: str | None = None  # Ruta local si está disponible


@dataclass(frozen=True)
class EstadoDocumento:
    """Estado documental de un folio."""

    folio: str
    identidad: str  # Identidad estable (no el número visible)
    revision: str  # Revisión del folio
    estado: str  # "borrador", "revision", "aprobado", "publicado"
    aprobado_por: str | None = None
    fecha_aprobacion: str | None = None


@dataclass(frozen=True)
class PuertaPublicacion:
    """Resultado de la puerta de publicación."""

    aprobada: bool
    bloqueos: tuple[str, ...] = ()
    advertencias: tuple[str, ...] = ()
    verificaciones_pendientes: tuple[str, ...] = ()
    identidad_candidato: str | None = None  # SHA-256 del candidato evaluado

    def to_dict(self) -> dict[str, Any]:
        return {
            "aprobada": self.aprobada,
            "bloqueos": list(self.bloqueos),
            "advertencias": list(self.advertencias),
            "verificaciones_pendientes": list(self.verificaciones_pendientes),
            "identidad_candidato": self.identidad_candidato,
        }


@dataclass(frozen=True)
class EntradaManifest:
    """Una entrada del manifiesto de entrega."""

    nombre: str
    ruta: str
    sha256: str
    bytes: int
    tipo_documento: TipoDocumentoDossier
    folio: str | None = None
    revision: str | None = None
    derivado_de: str | None = None  # Nombre de la entrada de la que se deriva, si aplica

    def to_dict(self) -> dict[str, Any]:
        return {
            "nombre": self.nombre,
            "ruta": self.ruta,
            "sha256": self.sha256,
            "bytes": self.bytes,
            "tipo_documento": self.tipo_documento.value,
            "folio": self.folio,
            "revision": self.revision,
            "derivado_de": self.derivado_de,
        }


@dataclass(frozen=True)
class ManifestEntrega:
    """Manifiesto de entrega de un dosier profesional."""

    revision: str
    humano_aceptado: bool
    released_for_manufacture: bool
    source_unchanged: bool
    source_sha256: str
    files: dict[str, str]  # nombre de entrada -> SHA-256
    entradas: tuple[EntradaManifest, ...] = ()
    indice_fuente: int = 0  # Índice del archivo fuente (compatibilidad histórica)
    nombre_fuente: str | None = None  # Nombre único del archivo fuente (identidad estable)

    def to_dict(self) -> dict[str, Any]:
        return {
            "revision": self.revision,
            "humano_aceptado": self.humano_aceptado,
            "released_for_manufacture": self.released_for_manufacture,
            "source_unchanged": self.source_unchanged,
            "source_sha256": self.source_sha256,
            "files": self.files,
            "entradas": [e.to_dict() for e in self.entradas],
            "indice_fuente": self.indice_fuente,
            "nombre_fuente": self.nombre_fuente,
        }


__all__ = [
    "EntradaManifest",
    "EstadoDocumento",
    "EstadoPublicacion",
    "ManifestEntrega",
    "PuertaPublicacion",
    "RecursoTrazado",
    "TipoDocumentoDossier",
    "TipoRecursoTrazado",
]
