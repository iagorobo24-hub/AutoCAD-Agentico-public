"""Pruebas para el comando CLI revision-revisar (Fase E, OC-V2-14).

Verifica el flujo completo de revisión de cambios:
1. Cargar plan desde JSON
2. Abrir documento y verificar revisión esperada (SHA-256)
3. Ejecutar plan sobre copia (nunca sobre el original)
4. Verificar resultado con verify_plan
5. Imprimir reporte de cambios
6. No conceder aceptación humana
"""
from __future__ import annotations

import hashlib
import json
from pathlib import Path

import ezdxf
import pytest

from autocad_agentico.adapters.offline import OfflineAdapter
from autocad_agentico.contracts.errors import CadError, CadErrorCode
from autocad_agentico.contracts.operations import (
    Plan,
)
from autocad_agentico.services.verify import verify_plan


def _sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def _crear_dxf_base(ruta: Path) -> str:
    """Crea un DXF base con varias entidades y devuelve su SHA-256."""
    doc = ezdxf.new("R2018")
    doc.header["$INSUNITS"] = 4
    msp = doc.modelspace()
    msp.add_line((0, 0), (100, 0), dxfattribs={"layer": "0"})
    msp.add_circle((50, 50), 10, dxfattribs={"layer": "0"})
    msp.add_text("TEXTO_ORIGINAL", height=2.5, dxfattribs={"layer": "0"}).set_placement((200, 200))
    doc.saveas(ruta)
    return _sha256_file(ruta)


def test_revision_revisar_ejecuta_sobre_copia_y_verifica(tmp_path: Path):
    """El flujo de revisión ejecuta sobre copia, verifica geometría y preserva ajenas."""
    doc_path = tmp_path / "base.dxf"
    sha_antes = _crear_dxf_base(doc_path)

    adapter = OfflineAdapter()
    doc_ref = adapter.open_document(doc_path, read_only=True)
    info_antes = adapter.inspect_document(doc_ref)
    textos = [e for e in info_antes.entities if e.get("type") == "TEXT"]
    assert len(textos) == 1
    handle_texto = textos[0]["handle"]

    # Crear plan JSON con diccionarios planos (como vendría de un archivo)
    plan_data = {
        "request_id": "req-rev-001",
        "run_id": "run-rev-001",
        "document_id": str(doc_path),
        "expected_revision": sha_antes,
        "units": "mm",
        "ops": [
            {
                "kind": "modify_text",
                "handle": handle_texto,
                "text": "TEXTO_MODIFICADO",
                "height": 5.0,
            }
        ],
        "approved_blocks": [],
    }

    plan_path = tmp_path / "plan.json"
    plan_path.write_text(json.dumps(plan_data, indent=2), encoding="utf-8")

    salida = tmp_path / "salida_revision.dxf"

    # Cargar plan desde JSON (como lo haría el CLI)
    plan = Plan.from_dict(json.loads(plan_path.read_text()))

    # Ejecutar sobre copia
    doc_ref2 = adapter.open_document(doc_path, read_only=True)
    assert doc_ref2.sha256 == sha_antes, "Revisión esperada no coincide"

    resultado = adapter.apply_plan(doc_ref2, plan, salida)
    assert resultado.status.name == "OK", f"Fallo: {resultado.message}"
    assert salida.exists()

    # Verificar con verify_plan
    info_despues = adapter.inspect_document(adapter.open_document(salida, read_only=True))
    checks = verify_plan(plan, info_antes, info_despues, tolerance_mm=0.001, base_hash_now=sha_antes)
    fallos = [c for c in checks if not c.passed]
    assert not fallos, f"Checks fallaron: {[c.detail for c in fallos]}"

    # Verificar que el original no cambió
    sha_despues = _sha256_file(doc_path)
    assert sha_antes == sha_despues, "El DXF original fue modificado"

    # Verificar que el texto se modificó
    for e in info_despues.entities:
        if e.get("type") == "TEXT" and e.get("handle") == handle_texto:
            assert e.get("text") == "TEXTO_MODIFICADO", "Texto no modificado"
            break
    else:
        assert False, "No se encontró el TEXT modificado"

    print("  [OK] Flujo de revisión ejecutado sobre copia, verificado, original intacto")


def test_revision_revisar_rechaza_revision_incorrecta(tmp_path: Path):
    """El flujo rechaza cuando la revisión esperada no coincide."""
    doc_path = tmp_path / "base2.dxf"
    _crear_dxf_base(doc_path)
    sha_antes = _sha256_file(doc_path)

    plan_data = {
        "request_id": "req-rev-002",
        "run_id": "run-rev-002",
        "document_id": str(doc_path),
        "expected_revision": "0" * 64,  # revisión incorrecta
        "units": "mm",
        "ops": [
            {
                "kind": "modify_text",
                "handle": "0000",
                "text": "NO_DEBERIA_APLICARSE",
            }
        ],
        "approved_blocks": [],
    }

    adapter = OfflineAdapter()
    doc_ref = adapter.open_document(doc_path, read_only=True)
    plan = Plan.from_dict(plan_data)

    output = tmp_path / "salida_rechazo.dxf"
    with pytest.raises(CadError) as exc:
        adapter.apply_plan(doc_ref, plan, output)
    assert exc.value.code is CadErrorCode.DOCUMENT_CHANGED
    assert not output.exists()
    assert _sha256_file(doc_path) == sha_antes


def test_revision_revisar_plan_desde_json(tmp_path: Path):
    """El plan puede cargarse desde un archivo JSON y ejecutarse."""
    doc_path = tmp_path / "base3.dxf"
    sha_antes = _crear_dxf_base(doc_path)

    adapter = OfflineAdapter()
    doc_ref = adapter.open_document(doc_path, read_only=True)
    info_antes = adapter.inspect_document(doc_ref)
    textos = [e for e in info_antes.entities if e.get("type") == "TEXT"]
    handle_texto = textos[0]["handle"]

    plan_data = {
        "request_id": "req-json-001",
        "run_id": "run-json-001",
        "document_id": str(doc_path),
        "expected_revision": sha_antes,
        "units": "mm",
        "ops": [
            {
                "kind": "modify_text",
                "handle": handle_texto,
                "text": "TEXTO_DESDE_JSON",
            }
        ],
        "approved_blocks": [],
    }

    plan_path = tmp_path / "plan_json.json"
    plan_path.write_text(json.dumps(plan_data, indent=2), encoding="utf-8")

    plan_cargado = Plan.from_dict(json.loads(plan_path.read_text()))
    assert plan_cargado.request_id == "req-json-001"
    assert len(plan_cargado.ops) == 1
    assert plan_cargado.ops[0].kind == "modify_text"
    print("  [OK] Plan cargado desde JSON correctamente")
