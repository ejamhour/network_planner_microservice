"""Manual and SQL replacement must produce ordinary, compilable AGU projects."""
import json
from pathlib import Path
import shutil

import pytest
from cisei_lib.project_io.compiled_scenario import build_scenario
from cisei_planning_sdk_v2.authoring import (
    prepare_derived_project, preview_replacements, ReplacementSetError,
)


@pytest.fixture
def agu(tmp_path):
    source = tmp_path / "source"
    source.mkdir()
    original = Path(__file__).resolve().parents[1] / "examples_v2/projects/v2_example_5_1_agu_orientacao"
    for name in ("scenario.toml", "nodes.csv", "attached_equipment.csv",
                 "antenna_library.yaml", "antenna_placements.toml"):
        shutil.copyfile(original / name, source / name)
    build_scenario(source)
    return source


POP = '''
[devices.access]
interfaces = ["ge_radio_1"]
connected = true
can_route = true
mount_height_m = 7

[assemblies.pair]
devices = ["access", "access"]

[[replacement]]
device_id = "AGU-S-P7-001:d0"
replace_with = "pair"
[replacement.link_assignment]
"d0:i0" = ["AGU-S-GE-001", "AGU-S-GE-002", "AGU-S-GE-018"]
"d1:i0" = ["AGU-S-GE-041:d0:i0", "AGU-S-GE-063"]
'''

B2B = '''
[assemblies.bridge]
devices = ["ge_radio_1", "ge_radio_2"]
[[assemblies.bridge.internal_links]]
src = "d0:i0"
dst = "d1:i0"
metric = 0.0

[[replacement]]
device_id = "AGU-S-GE-014:d0"
replace_with = "bridge"
[replacement.link_assignment]
"d0:i0" = ["AGU-S-GE-011", "AGU-S-GE-058"]
"d1:i0" = ["AGU-S-GE-015"]
'''


@pytest.mark.parametrize("sql", [False, True])
def test_pop_and_bridge(agu, tmp_path, sql, monkeypatch):
    recipe = tmp_path / "extension.toml"
    destination = tmp_path / "new"
    text = POP + B2B
    if sql:
        text = """[sets.roots]
select = "SELECT device_id FROM devices WHERE site_id = 'AGU-S-P7-001'"
""" + text.replace('device_id = "AGU-S-P7-001:d0"', 'from_set = "roots"')
    else:
        monkeypatch.setattr("sqlite3.connect", lambda *a: pytest.fail("manual recipe used SQL"))
    recipe.write_text(text)
    before = (agu / "compiled_scenario.json").read_bytes()
    preview = preview_replacements(agu, recipe=recipe)
    assert not destination.exists()
    assert preview['assignments'][1]['internal_links'][0]['metric'] == 0.0
    result = prepare_derived_project(agu, destination, recipe=recipe)
    assert result["assignments"] == preview["assignments"]
    assert result["changed_count"] == 2 and not result["affected_links"]
    assert (agu / "compiled_scenario.json").read_bytes() == before
    network = json.loads(build_scenario(destination).read_bytes())
    sites = {s["site_id"]: s for s in network["sites"]}
    assert len(sites["AGU-S-GE-014"]["devices"]) == 2
    assert len(sites["AGU-S-P7-001"]["devices"]) == 2
    links = network["net"]["candidate_edges"]
    assert sum(e["kind"] == "rf" for e in links) == 59
    assert sum(e["kind"] == "internal" for e in links) == 7
    assert {e["dst"] for e in links if e["src"] == "AGU-S-P7-001:d1:i0"} == {
        "AGU-S-GE-041:d0:i0", "AGU-S-GE-063:d0:i0"}
    assert any(e["src"].startswith("AGU-S-GE-014:d1:") and
               e["dst"].startswith("AGU-S-GE-015:") for e in links)


@pytest.mark.parametrize("bad", [
    POP.replace(', "AGU-S-GE-063"', ''),
    POP.replace('AGU-S-GE-063', 'AGU-S-GE-001'),
    POP.replace('d1:i0', 'd2:i0'),
    POP.replace('device_id =', 'from_set = "pop"\ndevice_id ='),
    POP.replace('AGU-S-P7-001:d0', 'unknown'),
    B2B.replace('metric = 0.0', 'metric = -1'),
])
def test_invalid_recipe_never_publishes(agu, bad, tmp_path):
    recipe = tmp_path / "extension.toml"
    recipe.write_text(bad)
    with pytest.raises(ReplacementSetError):
        preview_replacements(agu, recipe=recipe)
    with pytest.raises(ReplacementSetError):
        prepare_derived_project(agu, tmp_path / "new", recipe=recipe)
    assert not (tmp_path / "new").exists()


def test_manual_profile_and_first_match(agu, tmp_path):
    recipe = tmp_path / "extension.toml"
    recipe.write_text("""
[[replacement]]
device_id = "AGU-S-GE-001:d0"
replace_with = "ge_radio_2"
[[replacement]]
device_id = "AGU-S-GE-001:d0"
replace_with = "ge_radio_3"
""")
    report = preview_replacements(agu, recipe=recipe)
    assert len(report["assignments"]) == 1
    assert report["assignments"][0]["replace_with"] == "ge_radio_2"
    assert report["diagnostics"][-1]["excluded"][0]["reason"] == "already_assigned"


def test_rewire_both_ends(agu, tmp_path):
    recipe = tmp_path / "extension.toml"
    recipe.write_text(POP + """
[[replacement]]
device_id = "AGU-S-GE-001:d0"
replace_with = "ge_radio_2"
[replacement.link_assignment]
"d0:i0" = ["AGU-S-P7-001"]
""")
    dest = tmp_path / "new"
    report = prepare_derived_project(agu, dest, recipe=recipe)
    network = json.loads(build_scenario(dest).read_bytes())
    a, b = [row["interface_ids"]["d0:i0"] for row in report["assignments"]]
    assert any((edge["src"], edge["dst"]) == (a, b) for edge in network["net"]["candidate_edges"])


def test_explicit_overwrite_backs_up_changed_project(agu, tmp_path):
    from cisei_planning_sdk_v2.authoring import prepare_replacement_project

    recipe = tmp_path / 'pop.toml'
    recipe.write_text(POP)
    dest = tmp_path / 'pop'
    prepare_replacement_project(agu, dest, recipe=recipe, overwrite=True)
    scenario = dest / 'scenario.toml'
    original = scenario.read_bytes()
    scenario.write_bytes(b'# manual edit')
    (dest / 'outputs').mkdir(exist_ok=True)
    (dest / 'outputs/previous.txt').write_text('previous')
    with pytest.raises(ReplacementSetError, match='Destination already contains'):
        prepare_replacement_project(agu, dest, recipe=recipe)
    backups = set()
    for _ in range(2):
        report = prepare_replacement_project(agu, dest, recipe=recipe, overwrite=True)
        backup = dest / report['previous_project_backup']
        assert backup not in backups
        backups.add(backup)
        assert scenario.read_bytes() == original
        assert not (dest / 'outputs').exists()
    assert any((b / 'inputs/scenario.toml').read_bytes() == b'# manual edit'
               and (b / 'generated/outputs/previous.txt').read_text() == 'previous'
               for b in backups)
