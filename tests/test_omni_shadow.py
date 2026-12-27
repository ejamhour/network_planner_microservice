import pytest

from cisei_lib.planners.shared.antenna_planner import AntennaPlanner, pole_shadow_loss_db

suggest = AntennaPlanner.suggest_omni_shadow


def test_clear_gap_crosses_north():
    result = suggest([240, 120, 180])
    assert result["shadow_azimuth_deg"] == 0
    assert result["minimum_clearance_deg"] == 90
    assert result["shadowed_indices"] == []
    assert suggest([-10])["shadow_azimuth_deg"] == 170


def test_weighted_unavoidable_shadow():
    angles = [0, 180, 360]
    assert suggest(angles, shadow_width_deg=180)["shadowed_indices"] == [1]
    result = suggest(angles, shadow_width_deg=180, weights=[1, 3, 1])
    assert result["shadowed_indices"] == [0, 2]
    assert result["losses_db"] == [8, 0, 8]
    assert result["losses_db"] == [
        pole_shadow_loss_db(bearing_deg=a, modifier=result) for a in angles
    ]


def test_no_clearance_at_exact_width():
    assert suggest([0, 90, 180, 270], shadow_width_deg=90)["shadowed_indices"] == [0]
    assert suggest([30, 90], shadow_width_deg=360)["shadowed_indices"] == [0, 1]
    assert suggest([30, 90], weights=[0, 0])["shadowed_indices"] == []


@pytest.mark.parametrize("options", [
    {"weights": []}, {"weights": [-1]}, {"weights": [float("nan")]},
    {"shadow_width_deg": 361}, {"shadow_width_deg": 0}, {"shadow_loss_db": -1},
    {"objective": "unknown"},
])
def test_invalid_inputs(options):
    with pytest.raises(ValueError):
        suggest([0], **options)


def test_missing_bearings():
    with pytest.raises(ValueError):
        suggest([])
