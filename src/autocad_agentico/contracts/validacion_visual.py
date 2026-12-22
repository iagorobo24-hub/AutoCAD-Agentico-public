"""Contratos de la validación VISUAL geométrica de un PDF publicado.

Hay dos niveles de comprobación, y no se confunden:

- **Estructural** (`services/publicacion.py`): el PDF abre, no está reparado,
  hay una página por hoja, el papel es el declarado y hay contenido (texto o
  geometría).
- **Visual geométrica** (este módulo): la hoja se rasteriza y se MIDE. Cuánta
  tinta tiene, cuánto papel ocupa, dónde está el contenido, si algo se sale de
  la caja y si dos revisiones son la misma hoja.

FRONTERA CON LA ACEPTACIÓN HUMANA (obligatorio): nada de lo que vive aquí
declara que un plano esté "aceptado", "aprobado", "conforme", "validado" ni
"liberado a fabricación". Los niveles se llaman `ESTRUCTURAL` y
`VISUAL_GEOMETRICA` precisamente para que no se lean como una decisión. La
aceptación de un expediente la firma una persona.

Lo que la validación visual NO hace, y por tanto no se insinúa en ningún
mensaje: no comprueba la corrección eléctrica del plano ni la legibilidad del
texto cuando la fuente es SHX (ahí el texto ES geometría y no hay glifo que
leer).

ESPACIO DE COORDENADAS (medido, no supuesto): `get_text()` y `get_drawings()`
devuelven coordenadas en el espacio **MediaBox sin rotar**; `page.rect` es el
rectángulo **rotado**. Todos los rectángulos de estos contratos están en
puntos PDF del espacio MediaBox, salvo que se diga otra cosa.
"""

from __future__ import annotations

from dataclasses import dataclass
from enum import Enum
from typing import Any


class NivelValidacion(str, Enum):
    """Hasta dónde llega la comprobación automática.

    No es una aceptación: es el alcance de lo que se ha MEDIDO.
    """

    #: Solo se comprobó la estructura del PDF (abre, páginas, papel, contenido).
    ESTRUCTURAL = "ESTRUCTURAL"
    #: Se midió además la hoja rasterizada: tinta, cobertura, recorte y diferencias.
    VISUAL_GEOMETRICA = "VISUAL_GEOMETRICA"
    #: No se evaluó el nivel visual (no se pidió, o no se pudo).
    NINGUNO = "NINGUNO"


class SeveridadVisual(str, Enum):
    """Cuánto pesa un hallazgo.

    - `bloqueante`: hay un defecto objetivo (hoja en blanco, contenido fuera de
      la caja, cajetín declarado y vacío). Se para la publicación.
    - `aviso`: el análisis no pudo cubrir algo (p. ej. falta numpy) o falta
      contexto (no se ha detectado marco). Se dice, no se tapa.
    - `dato`: la medida es intermedia (poco trazo, poca cobertura). Un plano con
      poco trazo es legítimo: lo decide una persona, no la máquina.
    """

    BLOQUEANTE = "bloqueante"
    AVISO = "aviso"
    DATO = "dato"


class EstadoComparacion(str, Enum):
    """Resultado de comparar dos páginas (o dos PDFs) píxel a píxel."""

    #: Mismos píxeles: SSIM >= 0,999999 y cero píxeles distintos.
    IDENTICA = "identica"
    #: Hay diferencia medible, pero la página sigue siendo la misma hoja.
    DISTINGUIBLE = "distinguible"
    #: La página es otra: SSIM <= 0,87 (calibrado sobre PDFs reales del repo).
    DISTINTA = "distinta"
    #: No se pueden comparar (tamaños distintos o la página falta en un PDF).
    NO_COMPARABLE = "no_comparable"


@dataclass(frozen=True)
class HallazgoVisual:
    """Un hecho medido sobre la hoja, con su peso."""

    codigo: str
    pagina: int | None
    severidad: SeveridadVisual
    mensaje: str

    def to_dict(self) -> dict[str, Any]:
        return {
            "codigo": self.codigo,
            "pagina": self.pagina,
            "severidad": self.severidad.value,
            "mensaje": self.mensaje,
        }


@dataclass(frozen=True)
class InformeVisualPagina:
    """Lo medido en UNA página del PDF.

    Las coordenadas están en puntos PDF del espacio MediaBox (sin rotar), el
    mismo en el que `get_text()` y `get_drawings()` devuelven las suyas.
    """

    #: Índice de la página, empezando en 1.
    indice: int
    #: Fracción de píxeles con gris < 250 (0..1). 0 = hoja en blanco.
    densidad_tinta: float
    #: Fracción del papel que ocupa la caja del contenido (0..1).
    cobertura: float
    #: Caja del contenido en puntos PDF. (0, 0, 0, 0) si no hay contenido.
    bbox_contenido: tuple[float, float, float, float]
    #: sha256 de los bytes del rasterizado: identidad de CONTENIDO de la página.
    #: Estable frente a diferencias de bytes del PDF (metadatos, compresión).
    hash_pixeles: str
    #: Palabras extraíbles. Con fuente SHX el texto es geometría: puede ser 0.
    palabras: int
    #: Elementos vectoriales trazados en la página.
    vectores: int
    #: True si la densidad de tinta es exactamente 0: no hay ni un píxel.
    vacia: bool
    #: Mayor rectángulo dibujado de la página (el marco de la hoja), si lo hay.
    marco: tuple[float, float, float, float] | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "indice": self.indice,
            "densidad_tinta": round(self.densidad_tinta, 6),
            "cobertura": round(self.cobertura, 6),
            "bbox_contenido": [round(v, 2) for v in self.bbox_contenido],
            "hash_pixeles": self.hash_pixeles,
            "palabras": self.palabras,
            "vectores": self.vectores,
            "vacia": self.vacia,
            "marco": None if self.marco is None else [round(v, 2) for v in self.marco],
        }


@dataclass(frozen=True)
class InformeVisual:
    """La medida visual de un PDF completo."""

    #: Ruta del PDF analizado.
    pdf: str
    #: Resolución del rasterizado en ppp.
    dpi: int
    paginas: tuple[InformeVisualPagina, ...]
    hallazgos: tuple[HallazgoVisual, ...]
    nivel: NivelValidacion = NivelValidacion.VISUAL_GEOMETRICA

    @property
    def bloqueantes(self) -> tuple[HallazgoVisual, ...]:
        """Los hallazgos que impiden dar por buena la publicación."""
        return tuple(h for h in self.hallazgos if h.severidad is SeveridadVisual.BLOQUEANTE)

    @property
    def paginas_vacias(self) -> tuple[int, ...]:
        """Índices de las páginas sin un solo píxel de tinta."""
        return tuple(p.indice for p in self.paginas if p.vacia)

    def to_dict(self) -> dict[str, Any]:
        return {
            "pdf": self.pdf,
            "dpi": self.dpi,
            "nivel": self.nivel.value,
            "paginas": [p.to_dict() for p in self.paginas],
            "hallazgos": [h.to_dict() for h in self.hallazgos],
            "bloqueantes": len(self.bloqueantes),
        }


@dataclass(frozen=True)
class RegionDeclarada:
    """Una zona de la hoja que el encargo declara (el cajetín, por ejemplo).

    El rectángulo va en milímetros de la hoja IMPRESA, con el origen en la
    esquina inferior izquierda, como en el dibujo.
    """

    nombre: str
    rect_mm: tuple[float, float, float, float]

    def to_dict(self) -> dict[str, Any]:
        return {"nombre": self.nombre, "rect_mm": list(self.rect_mm)}


@dataclass(frozen=True)
class RegionAnalizada:
    """La densidad de tinta medida dentro de una región declarada."""

    pagina: int
    nombre: str
    rect_mm: tuple[float, float, float, float]
    densidad_tinta: float
    vacia: bool

    def to_dict(self) -> dict[str, Any]:
        return {
            "pagina": self.pagina,
            "nombre": self.nombre,
            "rect_mm": [round(v, 2) for v in self.rect_mm],
            "densidad_tinta": round(self.densidad_tinta, 6),
            "vacia": self.vacia,
        }


@dataclass(frozen=True)
class ComparacionPagina:
    """La comparación de UNA página entre dos revisiones."""

    indice: int
    estado: EstadoComparacion
    #: Índice de similitud (0..1). None si no se pudo comparar.
    ssim: float | None = None
    #: Fracción de píxeles con diferencia de gris > 8. None si no se pudo comparar.
    fraccion_pixeles_distintos: float | None = None
    #: Caja de la zona que difiere, en puntos PDF del MediaBox de la base.
    bbox_diferencias: tuple[float, float, float, float] | None = None
    hash_previo: str | None = None
    hash_nuevo: str | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "indice": self.indice,
            "estado": self.estado.value,
            "ssim": None if self.ssim is None else round(self.ssim, 6),
            "fraccion_pixeles_distintos": (
                None if self.fraccion_pixeles_distintos is None
                else round(self.fraccion_pixeles_distintos, 6)
            ),
            "bbox_diferencias": (
                None if self.bbox_diferencias is None
                else [round(v, 2) for v in self.bbox_diferencias]
            ),
            "hash_previo": self.hash_previo,
            "hash_nuevo": self.hash_nuevo,
        }


@dataclass(frozen=True)
class ComparacionRevision:
    """La comparación de dos revisiones del mismo documento."""

    estado: EstadoComparacion
    paginas: tuple[ComparacionPagina, ...]
    #: Media del SSIM de las páginas comparables. None si no hubo ninguna.
    similitud_global: float | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "estado": self.estado.value,
            "similitud_global": (
                None if self.similitud_global is None else round(self.similitud_global, 6)
            ),
            "paginas": [p.to_dict() for p in self.paginas],
        }


__all__ = [
    "ComparacionPagina",
    "ComparacionRevision",
    "EstadoComparacion",
    "HallazgoVisual",
    "InformeVisual",
    "InformeVisualPagina",
    "NivelValidacion",
    "RegionAnalizada",
    "RegionDeclarada",
    "SeveridadVisual",
]
