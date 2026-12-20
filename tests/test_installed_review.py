from pathlib import Path

import pytest

from app.calibration.reconfiguration import Review, review


@pytest.fixture
def study():
    folder = Path(__file__).resolve().parents[1] / "examples_v2/projects/v2_e13_01_diagnostico_agu"
    return Review(project=folder.name, result=(folder / "result.json").read_bytes().decode(),
                  evaluation=(folder / "evaluation.json").read_bytes().decode())


def test_review_suggestions_and_confirmation(study):
    proposal = review(study)
    assert len(proposal["choices"]) == 59
    assert not proposal["impact"]["removed_links"]
    assert "document" not in proposal
    assert all(c["category"] == "review_design" for c in proposal["choices"]
               if c["link_id"] in proposal["suggestions"])
    study.requests = [dict(link_id=k, mode="link") for k in proposal["suggestions"]]
    study.expected_source = proposal["source"]
    study.confirm = True
    doc = review(study)["document"]
    assert doc["remove_links"] == sorted(proposal["suggestions"])
    assert not doc["remove_devices"]
    study.saved = doc
    assert review(study)["document"] == doc
    study.saved["remove_links"].pop()
    with pytest.raises(ValueError, match="Saved decision"):
        review(study)


def test_widget_preview_matches_server(study):
    import json
    from cisei_planning_sdk_v2._preferred_tree import PreferredTree

    tree = PreferredTree(study.project, json.loads(study.result), json.loads(study.evaluation)["installed"])
    for choice in review(study)["choices"]:
        for mode in ("link", "subtree"):
            key = choice["link_id"]
            study.requests = [dict(link_id=key, mode=mode)]
            local = tree.preview({key: mode}, [])
            server = review(study)
            assert all(server[k] == v for k, v in local.items())

    parent = next(k for k, e in tree.edges.items() if e["dst_site"] == "AGU-S-GE-004")
    impact = tree.preview({parent: "subtree"}, [])["impact"]
    child = next(k for k in impact["removed_links"] if k != parent and tree.edges[k]["kind"] == "rf")
    selection = {parent: "subtree", child: "link"}
    study.requests = [dict(link_id=k, mode=v) for k, v in selection.items()]
    study.repeater_devices = impact["eligible_repeater_devices"][:1]
    assert tree.preview(selection, study.repeater_devices)["impact"] == review(study)["impact"]


def test_review_protects_equipment_and_requires_explicit_removal(study):
    edge = next(c for c in review(study)["choices"] if c["dst"] == "AGU-S-GE-004")
    study.requests = [dict(link_id=edge["link_id"], mode="subtree")]
    impact = review(study)["impact"]
    assert len(impact["removed_links"]) == 7
    assert len(impact["protected_devices"]) == 4
    assert not impact["removed_devices"]
    study.repeater_devices = impact["protected_devices"][:1]
    with pytest.raises(ValueError, match="unprotected"):
        review(study)
    study.repeater_devices = impact["eligible_repeater_devices"][:1]
    assert review(study)["impact"]["removed_devices"] == study.repeater_devices
