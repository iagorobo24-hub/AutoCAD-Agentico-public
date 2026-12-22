"""Contratos de la Auditoría Gráfica Automática (CB-AI-09).

Define los hallazgos, defectos, severidades y el informe estructurado que
produce la auditoría gráfica de un PDF publicado o de un DXF.

La auditoría visual NO es una aceptación: mide, informa y propone, pero no
aprueba ni libera a fabricación.
"""

from __future__ import annotations

from dataclasses import dataclass
from enum import Enum
from typing import Any


class TipoDefectoGrafico(str, Enum):
    """Tipos de defecto detectable en la auditoría gráfica."""

    # --- Cajetín ---
    TEXTO_FUERA_DE_CELDA = "texto_fuera_de_celda"
    IDENTIDAD_INCORRECTA = "identidad_incorrecta"
    ATRIBUTO_FALTANTE = "atributo_faltante"
    CAMPO_TRUNCADO = "campo_truncado"
    REVISION_INCOHERENTE = "revision_incoherente"
    NUMERACION_ERRONEA = "numeracion_erronea"
    LOGO_AUSENTE = "logo_ausente"
    ELEMENTOS_SUPERPUESTOS = "elementos_superpuestos"

    # --- Composición ---
    ELEMENTO_FUERA_DE_MARCO = "elemento_fuera_de_marco"
    TEXTOS_SOLAPADOS = "textos_solapados"
    SIMBOLO_MAL_ALINEADO = "simbolo_mal_alinado"
    CONDUCTOR_INTERRUMPIDO = "conductor_interrumpido"
    ETIQUETAS_SUPERPUESTAS = "etiquetas_superpuestas"
    ESPACIO_EXCESIVO = "espacio_excesivo"
    FOLIO_VACIO = "folio_vacio"
    FOLIO_INCOMPLETO = "folio_incompleto"
    REVISION_OLVIDADA = "revision_olvidada"
    NOTA_PROVISIONAL_VISIBLE = "nota_provisional_visible"
    CAPAS_INCOMPATIBLES = "capas_incompatibles"

    # --- Presentación ---
    FOLIO_LAYOUT_NO_COINCIDEN = "folio_layout_no_coinciden"
    VIEWPORT_ERRONEO = "viewport_erroneo"
    ESCALA_ERRONEA = "escala_erronea"
    ORIENTACION_ERRONEA = "orientacion_erronea"
    AREA_IMPRESION_INCORRECTA = "area_impresion_incorrecta"
    VIEWPORT_NO_BLOQUEADO = "viewport_no_bloqueado"
    ORDEN_INCORRECTO = "orden_incorrecto"
    CONFIGURACION_TRAZADO_INVALIDA = "configuracion_trazado_invalida"


class SeveridadDefecto(str, Enum):
    """Severidad de un defecto gráfico."""

    CRITICA = "critica"   # Impide la publicación: folio en blanco, marco ausente
    ALTA = "alta"         # Defecto objetivo que afecta a legibilidad/fabricación
    MEDIA = "media"       # Defecto que debe revisarse pero no bloquea
    BAJA = "baja"         # Preferencia estética o aviso menor


class EstadoResolucion(str, Enum):
    """Estado de resolución de un hallazgo."""

    ABIERTO = "abierto"
    EN_REVISION = "en_revision"
    CORREGIDO = "corregido"
    RECHAZADO_POR_HUMANO = "rechazado_por_humano"
    ACEPTADO_RIESGO = "aceptado_riesgo"


@dataclass(frozen=True)
class DefectoGrafico:
    """Un defecto detectado en la auditoría gráfica."""

    tipo: TipoDefectoGrafico
    severidad: SeveridadDefecto
    folio: str | None  # Número de folio afectado, si aplica
    pagina: int | None  # Índice de página (desde 1)
    ubicacion_mm: tuple[float, float] | None  # (x, y) en mm de la hoja
    evidencia: str  # Descripción legible de la evidencia
    valor_medido: str | None  # Valor medido (p. ej. "12.5 pt fuera de celda")
    valor_esperado: str | None  # Valor esperado o límite
    correccion_propuesta: str  # Qué se debe hacer para corregir
    requiere_intervencion_humana: bool  # True si no puede corregirse automáticamente
    estado: EstadoResolucion = EstadoResolucion.ABIERTO

    def to_dict(self) -> dict[str, Any]:
        return {
            "tipo": self.tipo.value,
            "severidad": self.severidad.value,
            "folio": self.folio,
            "pagina": self.pagina,
            "ubicacion_mm": list(self.ubicacion_mm) if self.ubicacion_mm else None,
            "evidencia": self.evidencia,
            "valor_medido": self.valor_medido,
            "valor_esperado": self.valor_esperado,
            "correccion_propuesta": self.correccion_propuesta,
            "requiere_intervencion_humana": self.requiere_intervencion_humana,
            "estado": self.estado.value,
        }


@dataclass(frozen=True)
class InformeAuditoriaGrafica:
    """Informe completo de auditoría gráfica de un documento."""

    documento: str  # Ruta del archivo auditado
    revision: str  # Revisión esperada del documento
    folio_count: int  # Número de folios auditados
    defectos: tuple[DefectoGrafico, ...]
    resumen_por_severidad: dict[str, int]
    resumen_por_tipo: dict[str, int]
    folios_con_defectos: tuple[str, ...]
    folios_sin_defectos: tuple[str, ...]
    bloqueantes: tuple[DefectoGrafico, ...]  # Defectos de severidad CRITICA
    requiere_intervencion_humana: bool  # True si hay defectos no autocorregibles
    apto_para_publicacion: bool  # False si hay defectos CRITICA sin resolver
    nivel_validacion: str = "VISUAL_GEOMETRICA"
    humana_aceptada: bool = False
    liberado_para_fabricacion: bool = False

    @property
    def total_defectos(self) -> int:
        return len(self.defectos)

    def to_dict(self) -> dict[str, Any]:
        return {
            "documento": self.documento,
            "revision": self.revision,
            "folio_count": self.folio_count,
            "total_defectos": self.total_defectos,
            "defectos": [d.to_dict() for d in self.defectos],
            "resumen_por_severidad": self.resumen_por_severidad,
            "resumen_por_tipo": self.resumen_por_tipo,
            "folios_con_defectos": list(self.folios_con_defectos),
            "folios_sin_defectos": list(self.folios_sin_defectos),
            "bloqueantes": [d.to_dict() for d in self.bloqueantes],
            "requiere_intervencion_humana": self.requiere_intervencion_humana,
            "apto_para_publicacion": self.apto_para_publicacion,
            "nivel_validacion": self.nivel_validacion,
            "humana_aceptada": self.humana_aceptada,
            "liberado_para_fabricacion": self.liberado_para_fabricacion,
        }


__all__ = [
    "DefectoGrafico",
    "EstadoResolucion",
    "InformeAuditoriaGrafica",
    "SeveridadDefecto",
    "TipoDefectoGrafico",
]
