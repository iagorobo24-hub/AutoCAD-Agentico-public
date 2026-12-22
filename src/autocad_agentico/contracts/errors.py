"""Errores tipados del dominio (ADR-003 de docs/ARQUITECTURA.md).

Nunca se devuelve éxito sin verificación posterior: un fallo o un
timeout se reporta con el estado correspondiente, no se silencia.
"""

from __future__ import annotations

from enum import Enum


class CadErrorCode(str, Enum):
    """Códigos de error previstos en ADR-003."""

    CAD_NOT_AVAILABLE = "CAD_NOT_AVAILABLE"
    CAPABILITY_UNSUPPORTED = "CAPABILITY_UNSUPPORTED"
    DOCUMENT_CHANGED = "DOCUMENT_CHANGED"
    INVALID_UNITS = "INVALID_UNITS"
    BLOCK_NOT_APPROVED = "BLOCK_NOT_APPROVED"
    CAD_BUSY = "CAD_BUSY"
    TIMEOUT_INDETERMINATE = "TIMEOUT_INDETERMINATE"
    VALIDATION_FAILED = "VALIDATION_FAILED"


class CadError(Exception):
    """Error de dominio con código estable para clientes y MCP."""

    def __init__(self, code: CadErrorCode, message: str) -> None:
        super().__init__(message)
        self.code = code
        self.message = message

    def __str__(self) -> str:  # pragma: no cover - trivial
        return f"[{self.code.value}] {self.message}"
