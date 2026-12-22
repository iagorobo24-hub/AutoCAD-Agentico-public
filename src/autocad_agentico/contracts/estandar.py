"""F5.2 — Contratos de trazabilidad para estándares CAD.

Define eslabones tipados para estándar, recurso, plantilla, documento,
revisión y publicación. Cada eslabón identifica su versión, hash SHA-256,
origen, estado de aprobación y dependencias.

Estados (orden estricto):
  valido_estructuralmente -> generado -> verificado_tecnicamente ->
  homologado_por_humano

La homologación siempre requiere intervención humana: nunca se otorga
automáticamente desde el código.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import datetime, timezone
from enum import Enum
from typing import Any

from autocad_agentico.contracts.errors import CadError, CadErrorCode

_SHA_RE = re.compile(r"^[0-9a-f]{64}$")
_NUMERO_REVISION_RE = re.compile(r"^R\d{2}$")


class EstadoEstandar(str, Enum):
    """Ciclo de vida de un estándar o recurso CAD."""

    VALIDO_ESTRUCTURALMENTE = "valido_estructuralmente"
    GENERADO = "generado"
    VERIFICADO_TECNICAMENTE = "verificado_tecnicamente"
    HOMOLOGADO_POR_HUMANO = "homologado_por_humano"


_TRANSICIONES: dict[EstadoEstandar, frozenset[EstadoEstandar]] = {
    EstadoEstandar.VALIDO_ESTRUCTURALMENTE: frozenset({EstadoEstandar.GENERADO}),
    EstadoEstandar.GENERADO: frozenset({EstadoEstandar.VERIFICADO_TECNICAMENTE}),
    EstadoEstandar.VERIFICADO_TECNICAMENTE: frozenset({EstadoEstandar.HOMOLOGADO_POR_HUMANO}),
    EstadoEstandar.HOMOLOGADO_POR_HUMANO: frozenset(),
}


def _ahora_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def _validar_sha256(valor: str, campo: str) -> None:
    if not isinstance(valor, str) or not _SHA_RE.fullmatch(valor):
        raise CadError(
            CadErrorCode.VALIDATION_FAILED,
            f"{campo} debe ser un SHA-256 hexadecimal de 64 caracteres, encontrado {valor!r}",
        )


def _validar_id(valor: str, campo: str) -> None:
    if not isinstance(valor, str) or not valor:
        raise CadError(
            CadErrorCode.VALIDATION_FAILED, f"{campo} debe ser texto no vacío"
        )


def _validar_numero_revision(valor: str, campo: str) -> None:
    if not isinstance(valor, str) or not _NUMERO_REVISION_RE.fullmatch(valor):
        raise CadError(
            CadErrorCode.VALIDATION_FAILED,
            f"{campo} debe tener formato RNN (ej. R01), encontrado {valor!r}",
        )


def _asegurar_tupla(valor: Any, campo: str) -> tuple[str, ...]:
    """Convierte una secuencia de textos en una tupla inmutable."""
    if isinstance(valor, str):
        raise CadError(
            CadErrorCode.VALIDATION_FAILED,
            f"{campo} debe ser una secuencia de textos, no un texto suelto",
        )
    if not isinstance(valor, (list, tuple, frozenset, set)):
        raise CadError(
            CadErrorCode.VALIDATION_FAILED,
            f"{campo} debe ser una secuencia de textos",
        )
    resultado = tuple(str(d) for d in valor)
    if not all(d for d in resultado):
        raise CadError(
            CadErrorCode.VALIDATION_FAILED,
            f"{campo} no debe contener textos vacíos",
        )
    return resultado


@dataclass(frozen=True)
class EslabonTrazabilidad:
    """Un eslabón de la cadena de trazabilidad estándar → recurso → documento.

    Cada eslabón es inmutable tras su creación. El hash SHA-256 identifica el
    contenido exacto; la versión identifica la revisión del estándar o
    recurso; el origen describe de dónde proviene; el estado indica su nivel
    de aprobación; las dependencias son IDs de eslabones previos.
    """

    id: str
    version: str
    sha256: str
    origen: str
    estado: EstadoEstandar
    dependencias: tuple[str, ...] = field(default_factory=tuple)
    fecha: str = field(default_factory=_ahora_iso)
    notas: str = ""

    def __post_init__(self) -> None:
        _validar_id(self.id, "id")
        _validar_id(self.version, "version")
        _validar_sha256(self.sha256, "sha256")
        _validar_id(self.origen, "origen")
        if not isinstance(self.estado, EstadoEstandar):
            raise CadError(CadErrorCode.VALIDATION_FAILED, "estado debe ser EstadoEstandar")
        # Convertir dependencias a tupla inmutable si se pasó una lista
        object.__setattr__(
            self,
            "dependencias",
            _asegurar_tupla(self.dependencias, "dependencias"),
        )


@dataclass(frozen=True)
class PerfilEstandar:
    """Perfil de estándar (EST-IND-01 v1.0.0) como eslabón de trazabilidad.

    Contenido declarativo (JSON). Es el primer eslabón: sin él no hay
    plantilla, documento ni publicación rastreables.
    """

    eslabon: EslabonTrazabilidad
    path_json: str
    claves_oblgatorias_presentes: bool = True
    problemas_estructura: tuple[str, ...] = field(default_factory=tuple)

    @property
    def es_valido_estructuralmente(self) -> bool:
        return (
            self.eslabon.estado == EstadoEstandar.VALIDO_ESTRUCTURALMENTE
            and self.claves_oblgatorias_presentes
            and not self.problemas_estructura
        )


@dataclass(frozen=True)
class RecursoCAD:
    """Recurso CAD generado a partir de un perfil de estándar.

    Puede ser un DWT, un CTB/STB, un bloque DWG de cajetín o símbolo.
    Se genera sobre copias, nunca sobre originales.
    """

    eslabon: EslabonTrazabilidad
    tipo_recurso: str  # "dwt", "ctb", "stb", "bloque_dwg"
    formato_plano: str  # "A4", "A3"...
    unidades: str
    perfil_origen_id: str  # id del PerfilEstandar del que deriva
    ruta_local: str


@dataclass(frozen=True)
class PlantillaCAD:
    """Plantilla CAD registrada (compatibilidad con cad_company_template.py).

    Wraps el registro de plantillas provisionales. El estado de registro
    usa los estados de cad_company_template (borrador, pendiente_aprobacion,
    homologada, rechazada); el estado de trazabilidad usa EstadoEstandar.
    """

    eslabon: EslabonTrazabilidad
    nombre_plantilla: str
    tipo_plantilla: str  # "dwt" o "ctb"
    estado_registro: str  # estados de cad_company_template.ESTADOS_PLANTILLA
    id_proyecto: str | None = None
    revision: str | None = None


@dataclass(frozen=True)
class DocumentoCAD:
    """Dibujos generados sobre una plantilla.

    Identificado por ruta y SHA-256. La revisión esperada se compara antes
    de cualquier escritura (idempotencia y recuperación).
    """

    eslabon: EslabonTrazabilidad
    path_dwg: str
    revision_esperada: str  # SHA-256 del documento base
    plantilla_origen_id: str  # id de la PlantillaCAD usada
    unidades: str


@dataclass(frozen=True)
class RevisionCAD:
    """Revisión de un documento CAD.

    Inmutable: una vez creada una revisión, su hash no cambia. Una nueva
    revisión es un nuevo eslabón con dependencia en la anterior.
    """

    eslabon: EslabonTrazabilidad
    documento_id: str  # id del DocumentoCAD base
    numero_revision: str  # ej. "R01", "R02"
    aprobada_por: str | None = None
    fecha_aprobacion: str | None = None

    def __post_init__(self) -> None:
        _validar_id(self.documento_id, "documento_id")
        _validar_numero_revision(self.numero_revision, "numero_revision")
        if self.aprobada_por is not None and not isinstance(self.aprobada_por, str):
            raise CadError(
                CadErrorCode.VALIDATION_FAILED,
                "aprobada_por debe ser texto o None",
            )
        if self.fecha_aprobacion is not None and not isinstance(self.fecha_aprobacion, str):
            raise CadError(
                CadErrorCode.VALIDATION_FAILED,
                "fecha_aprobacion debe ser texto o None",
            )


@dataclass(frozen=True)
class PublicacionPDF:
    """Publicación PDF de un documento/revisión.

    Hash del PDF, número de páginas, método de trazado y resultado de
    preflight/postflight. El eslabón debe incluir la revisión como
    dependencia y su SHA-256 debe ser válido.
    """

    eslabon: EslabonTrazabilidad
    revision_id: str  # id de la RevisionCAD publicada
    path_pdf: str
    paginas: int
    metodo: str  # "plot_por_hoja", "exportpdf", "plot_model"
    sha256_pdf: str
    preflight_ok: bool
    postflight_ok: bool

    def __post_init__(self) -> None:
        _validar_id(self.revision_id, "revision_id")
        _validar_id(self.path_pdf, "path_pdf")
        if not isinstance(self.paginas, int) or isinstance(self.paginas, bool) or self.paginas < 1:
            raise CadError(
                CadErrorCode.VALIDATION_FAILED,
                "paginas debe ser un entero >= 1",
            )
        if self.metodo not in {"plot_por_hoja", "exportpdf", "plot_model"}:
            raise CadError(
                CadErrorCode.VALIDATION_FAILED,
                f"metodo no permitido: {self.metodo!r}",
            )
        _validar_sha256(self.sha256_pdf, "sha256_pdf")
        if self.sha256_pdf != self.eslabon.sha256:
            raise CadError(
                CadErrorCode.VALIDATION_FAILED,
                "sha256_pdf debe coincidir con el hash del eslabon de trazabilidad",
            )
        if not isinstance(self.preflight_ok, bool) or not isinstance(self.postflight_ok, bool):
            raise CadError(
                CadErrorCode.VALIDATION_FAILED,
                "preflight_ok y postflight_ok deben ser booleanos",
            )


# ---------------------------------------------------------------------------
# Homologación segura (P0)
# ---------------------------------------------------------------------------

class HomologacionInvalida(CadError):
    """Error específico cuando se intenta homologar sin evidencia de aprobación humana."""


def avanzar_estado(
    actual: EstadoEstandar,
    nuevo: EstadoEstandar,
    *,
    aprobado_por: str | None = None,
    fecha_aprobacion: str | None = None,
    evidencia_sha256: str | None = None,
) -> EstadoEstandar:
    """Valida una transición de estado.

    La transición a HOMOLOGADO_POR_HUMANO requiere obligatoriamente:
      - `aprobado_por`: identidad de quien aprueba
      - `fecha_aprobacion`: fecha de la aprobación
      - `evidencia_sha256`: SHA-256 del recurso/versión que se aprueba

    Además, se exige un verificador de aprobaciones situado en un límite de
    confianza real (no proporcionado por el llamante). Como no existe dicho
    mecanismo en esta versión, la transición a HOMOLOGADO_POR_HUMANO
    permanece bloqueada de forma permanente. No se simula aprobación humana.

    Si falta cualquiera de los campos requeridos, la transición se rechaza
    de forma segura y se deja pendiente.
    """
    permitidos = _TRANSICIONES.get(actual, frozenset())
    if nuevo not in permitidos:
        raise CadError(
            CadErrorCode.VALIDATION_FAILED,
            f"transición no permitida: {actual.value} -> {nuevo.value}",
        )

    if nuevo == EstadoEstandar.HOMOLOGADO_POR_HUMANO:
        if not aprobado_por or not isinstance(aprobado_por, str) or not aprobado_por.strip():
            raise HomologacionInvalida(
                CadErrorCode.VALIDATION_FAILED,
                "homologación requiere aprobado_por (identidad del aprobador)",
            )
        if not fecha_aprobacion or not isinstance(fecha_aprobacion, str) or not fecha_aprobacion.strip():
            raise HomologacionInvalida(
                CadErrorCode.VALIDATION_FAILED,
                "homologación requiere fecha_aprobacion",
            )
        if not evidencia_sha256 or not isinstance(evidencia_sha256, str) or not _SHA_RE.fullmatch(evidencia_sha256):
            raise HomologacionInvalida(
                CadErrorCode.VALIDATION_FAILED,
                "homologación requiere evidencia_sha256 válida (SHA-256 del recurso)",
            )
        # No existe un verificador de aprobaciones en un límite de confianza
        # real. El parámetro verificador_aprobaciones se eliminó para evitar
        # que un llamante pase un verificador arbitrario y salte el control
        # de autorización. Sin un mecanismo confiable, la homologación está
        # bloqueada.
        raise HomologacionInvalida(
            CadErrorCode.VALIDATION_FAILED,
            "homologación bloqueada: no existe verificador de aprobaciones en "
            "un límite de confianza real; no se puede simular aprobación humana",
        )

    return nuevo


def nuevo_eslabon(
    id_: str,
    version: str,
    sha256: str,
    origen: str,
    estado: EstadoEstandar = EstadoEstandar.VALIDO_ESTRUCTURALMENTE,
    dependencias: tuple[str, ...] | list[str] = (),
    notas: str = "",
) -> EslabonTrazabilidad:
    """Crea un eslabón de trazabilidad inmutable.

    No permite crear directamente un eslabón en estado HOMOLOGADO_POR_HUMANO:
    la homologación solo puede alcanzarse mediante `avanzar_estado()` con un
    verificador de aprobaciones situado en un límite de confianza real. Como
    no existe dicho mecanismo, la homologación permanece bloqueada y solo se
    admiten estados provisionales (valido_estructuralmente, generado,
    verificado_tecnicamente).
    """
    if estado == EstadoEstandar.HOMOLOGADO_POR_HUMANO:
        raise HomologacionInvalida(
            CadErrorCode.VALIDATION_FAILED,
            "no se puede crear un eslabón directamente homologado; "
            "la homologación requiere avanzar_estado() con un verificador de "
            "aprobaciones en un límite de confianza real",
        )
    return EslabonTrazabilidad(
        id=id_,
        version=version,
        sha256=sha256,
        origen=origen,
        estado=estado,
        dependencias=dependencias,
        notas=notas,
    )


__all__ = [
    "DocumentoCAD",
    "EslabonTrazabilidad",
    "EstadoEstandar",
    "HomologacionInvalida",
    "PerfilEstandar",
    "PublicacionPDF",
    "RecursoCAD",
    "RevisionCAD",
    "avanzar_estado",
    "nuevo_eslabon",
]
