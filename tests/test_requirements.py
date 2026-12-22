
import pytest

from autocad_agentico.contracts.errors import CadError, CadErrorCode
from autocad_agentico.contracts.requirements import (
    FrameRequirements,
    LaneSpec,
    MountingSpec,
    RequirementStatus,
)


def test_frame_requirements_valido():
    req = FrameRequirements(
        order_id="OC-2026-001",
        profile="cuadro_estandar",
        units="mm",
        plate_width_mm=800.0,
        plate_height_mm=600.0,
        lanes=[LaneSpec(family="interruptor", quantity=12)],
        mounting=MountingSpec(min_clearance_mm=25.0),
    )
    assert req.status is RequirementStatus.RECEIVED
    assert req.lanes[0].quantity == 12


def test_frame_requirements_unidades_invalidas():
    with pytest.raises(ValueError, match="units"):
        FrameRequirements(
            order_id="OC-2026-001",
            profile="cuadro_estandar",
            units="furlongs",
            plate_width_mm=800.0,
            plate_height_mm=600.0,
        )


def test_frame_requirements_dimensiones_no_positivas():
    with pytest.raises(ValueError, match="positivas"):
        FrameRequirements(order_id="x", profile="p", units="mm", plate_width_mm=0.0, plate_height_mm=100.0)


def test_lane_cantidad_negativa_rechazada():
    with pytest.raises(ValueError, match="negativa"):
        LaneSpec(family="contactor", quantity=-1)


def test_cad_error_codigo_estable():
    err = CadError(CadErrorCode.CAPABILITY_UNSUPPORTED, "prueba")
    assert err.code is CadErrorCode.CAPABILITY_UNSUPPORTED
    assert "CAPABILITY_UNSUPPORTED" in str(err)
