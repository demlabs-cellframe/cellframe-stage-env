"""Regression tests for consensus-safe stage-env config generation."""

from pathlib import Path
from types import SimpleNamespace
import sys

import pytest
from jinja2 import Template

STAGE_ENV_ROOT = Path(__file__).parent.parent.parent
sys.path.insert(0, str(STAGE_ENV_ROOT))

from src.network.manager import NetworkManager


def _render_zerochain(**context):
    template_path = STAGE_ENV_ROOT / "config" / "templates" / "chains" / "zerochain.cfg.j2"
    return Template(template_path.read_text()).render(**context)


def test_zerochain_template_uses_dag_poa_for_legacy_esbocs_mainchain():
    rendered = _render_zerochain(
        consensus_section="esbocs",
        network_name="stagenet",
        auth_certs_number=3,
        auth_certs_number_verify=2,
        events_sign_cert="stagenet.root.pvt.0",
    )
    lines = rendered.splitlines()
    assert "consensus=dag_poa" in lines
    assert "[dag-poa]" in lines
    assert "is_add_directly=false" in lines
    assert "auth_certs_number_verify=2" in lines


def test_zerochain_template_keeps_chipchain_mode():
    rendered = _render_zerochain(
        consensus_section="chipchain",
        zerochain_consensus_section="chipchain",
        network_name="stagenet",
        min_validators_count=2,
        validators_addrs="[addr1,addr2]",
        events_sign_cert="stagenet.root.pvt.0",
    )
    lines = rendered.splitlines()
    assert "consensus=chipchain" in lines
    assert "[chipchain]" in lines
    assert "[dag-poa]" not in lines


def test_zerochain_template_defaults_to_round_consensus():
    rendered = _render_zerochain(
        consensus_section="dag_poa",
        network_name="stagenet",
        auth_certs_number=3,
        auth_certs_number_verify=2,
    )
    assert "is_add_directly=false" in rendered.splitlines()


def test_phase2_scenario_selected_by_consensus_and_version(tmp_path):
    def pick(consensus_type, version, filenames):
        genesis_dir = tmp_path / "scenarios" / "genesis" / version
        genesis_dir.mkdir(parents=True, exist_ok=True)
        for name in filenames:
            (genesis_dir / name).touch()
        fake = SimpleNamespace(
            topology=SimpleNamespace(consensus=SimpleNamespace(type=consensus_type)),
            base_path=tmp_path,
            _genesis_version_dir=version,
        )
        return NetworkManager._default_phase2_scenario(fake)

    assert pick("esbocs", "v5.8", ["phase2_esbocs.yml"]) == "phase2_esbocs.yml"
    assert pick("chipchain", "v6.x", ["phase2_chipchain.yml", "phase2_esbocs.yml"]) == "phase2_chipchain.yml"
    assert pick("pos", "6.0", ["phase2_esbocs.yml"]) == "phase2_esbocs.yml"


def test_genesis_scenarios_do_not_weaken_verify_threshold():
    for scenario in (STAGE_ENV_ROOT / "scenarios" / "genesis").rglob("*.yml"):
        content = scenario.read_text()
        assert 'auth_certs_number_verify: "1"' not in content, scenario
