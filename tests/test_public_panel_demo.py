"""End-to-end integration test for the independently authored synthetic panel."""
import json
from pathlib import Path
import runpy
import sys


def test_synthetic_panel_workflow(tmp_path, monkeypatch):
    script = Path(__file__).resolve().parents[1] / 'examples' / 'panel_demo.py'
    output = tmp_path / 'panel'
    monkeypatch.setattr(sys, 'argv', [str(script), str(output)])
    runpy.run_path(str(script), run_name='__main__')
    data = json.loads((output / 'verification.json').read_text(encoding='utf8'))
    assert data['components_placed'] == data['components_requested'] == 26
    assert data['layout_issues'] == 0 and data['bom_matches_blocks']
    assert data['cad_audit_errors'] == data['cad_audit_fixes'] == 0
    assert sum(stage['operations'] for stage in data['stages']) == 571
    assert all(check['passed'] for stage in data['stages'] for check in stage['checks'])
    assert (output / '03-panel.dxf').is_file() and (output / 'bom.csv').is_file()
