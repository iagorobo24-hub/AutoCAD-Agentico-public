"""Offline DXF adapter, no native CAD session required."""
from autocad_agentico.adapters.base import CadAdapter, CadCapabilities
from autocad_agentico.adapters.offline import OfflineAdapter
from autocad_agentico.contracts.errors import CadError, CadErrorCode
__all__ = ["CadAdapter", "CadCapabilities", "CadError", "CadErrorCode", "OfflineAdapter"]
