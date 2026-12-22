
import pytest

from autocad_agentico.adapters import CadError, CadErrorCode
from autocad_agentico.adapters.offline import OfflineAdapter


def test_offline_sin_ezdxf_lanza_capability(tmp_path, monkeypatch):
    """Si ezdxf no está disponible: error tipado, no ImportError."""
    import autocad_agentico.adapters.offline as offline_module

    monkeypatch.setattr(offline_module, "ezdxf", None)
    with pytest.raises(CadError) as excinfo:
        OfflineAdapter()
    assert excinfo.value.code is CadErrorCode.CAPABILITY_UNSUPPORTED
