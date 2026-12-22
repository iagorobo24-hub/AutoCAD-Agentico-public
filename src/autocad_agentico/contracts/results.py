"""Resultado de un plan (ADR-003): nunca éxito sin verificación posterior."""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum
from typing import Any


class PlanStatus(str, Enum):
    OK = "ok"
    REJECTED = "rejected"
    FAILED = "failed"
    INDETERMINATE = "indeterminate"


@dataclass(frozen=True)
class Check:
    name: str
    passed: bool
    detail: str = ""


@dataclass
class PlanResult:
    status: PlanStatus
    backend: str
    request_id: str
    document_id: str
    revision_before: str
    revision_after: str | None = None
    output_path: str | None = None
    handles_affected: list[str] = field(default_factory=list)
    checks: list[Check] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    error_code: str | None = None
    message: str = ""

    @property
    def verified(self) -> bool:
        """Verificado solo si es OK y todas las comprobaciones pasan (y hay al menos una)."""
        return self.status is PlanStatus.OK and bool(self.checks) and all(c.passed for c in self.checks)

    def to_dict(self) -> dict[str, Any]:
        return {
            "status": self.status.value,
            "backend": self.backend,
            "request_id": self.request_id,
            "document_id": self.document_id,
            "revision_before": self.revision_before,
            "revision_after": self.revision_after,
            "output_path": self.output_path,
            "handles_affected": list(self.handles_affected),
            "checks": [{"name": c.name, "passed": c.passed, "detail": c.detail} for c in self.checks],
            "warnings": list(self.warnings),
            "error_code": self.error_code,
            "message": self.message,
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> PlanResult:
        return cls(
            status=PlanStatus(data["status"]),
            backend=data["backend"],
            request_id=data["request_id"],
            document_id=data["document_id"],
            revision_before=data["revision_before"],
            revision_after=data.get("revision_after"),
            output_path=data.get("output_path"),
            handles_affected=list(data.get("handles_affected", [])),
            checks=[Check(**c) for c in data.get("checks", [])],
            warnings=list(data.get("warnings", [])),
            error_code=data.get("error_code"),
            message=data.get("message", ""),
        )
