"""Contratos de dominio: errores tipados, unidades, requisitos, operaciones y resultados."""

from autocad_agentico.contracts.errors import CadError, CadErrorCode
from autocad_agentico.contracts.operations import (
    AddDimension,
    AddPolyline,
    AddText,
    CreateLayer,
    DeleteEntity,
    InsertBlock,
    InsertDrawingBlock,
    MoveBlock,
    Operation,
    Plan,
    UpdateBlockAttributes,
    operation_from_dict,
    validate_plan,
)
from autocad_agentico.contracts.requirements import (
    FrameRequirements,
    LaneSpec,
    MountingSpec,
    RequirementStatus,
)
from autocad_agentico.contracts.results import Check, PlanResult, PlanStatus

# Los contratos de trazabilidad F5.2 se importan desde autocad_agentico.contracts.estandar
# (no desde contracts.__init__) para evitar importación circular con contracts.errors.

__all__ = [
    "AddDimension",
    "AddPolyline",
    "AddText",
    "CadError",
    "CadErrorCode",
    "Check",
    "CreateLayer",
    "DeleteEntity",
    "FrameRequirements",
    "InsertBlock",
    "InsertDrawingBlock",
    "LaneSpec",
    "MountingSpec",
    "MoveBlock",
    "Operation",
    "Plan",
    "PlanResult",
    "PlanStatus",
    "RequirementStatus",
    "UpdateBlockAttributes",
    "operation_from_dict",
    "validate_plan",
]
