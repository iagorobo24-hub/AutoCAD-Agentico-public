"""Carga y validación de perfiles de estándares (base de F3-01).

Núcleo sin dependencias: validación estructural mínima. Las reglas
completas de negocio llegarán con F3-01 a partir de los perfiles
aprobados en a user-supplied profile.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path

REQUIRED_KEYS = ("version", "units", "autocad_version")


@dataclass
class StandardsProfile:
    """Perfil de estándares cargado y validado estructuralmente."""

    name: str
    path: Path
    data: dict = field(repr=False, default_factory=dict)
    problems: list[str] = field(default_factory=list)

    @property
    def is_valid(self) -> bool:
        return not self.problems


def load_profile(path: Path) -> StandardsProfile:
    """Carga un JSON de estándares y devuelve problemas, no excepciones.

    Un fichero inválido no revienta: se reporta como perfil inválido
    con su lista de problemas para revisión humana.
    """
    profile = StandardsProfile(name=path.stem, path=path)
    try:
        profile.data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        profile.problems.append(f"No se pudo leer/parsear: {exc}")
        return profile

    if not isinstance(profile.data, dict):
        profile.problems.append("El fichero debe ser un objeto JSON")
        return profile

    for key in REQUIRED_KEYS:
        if key not in profile.data:
            profile.problems.append(f"Falta clave obligatoria: {key}")

    units = profile.data.get("units")
    if not isinstance(units, str) or units not in {"mm", "cm", "m", "in"}:
        profile.problems.append(f"units no soportadas: {units!r}")

    return profile
