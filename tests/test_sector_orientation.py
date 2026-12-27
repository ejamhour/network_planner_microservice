import pytest

from cisei_lib.planners.shared.antenna_planner import AntennaPlanner

suggest = AntennaPlanner.suggest_sector_orientation


def test_common_rotation_and_fixed_sector():
    result = suggest([90, 180], azimuths_deg=[0, 180], beamwidths_deg=[30, 30],
                     tunable=[True, False], step_deg=30)
    assert result["before"]["loads"] == [0, 1]
    assert result["after"]["rotation_deg"] == 90
    assert result["after"]["azimuths"] == [90, 180]
    assert result["after"]["score"] == 0


def test_overlap_wraparound_eligibility_and_duplicate_bearings():
    result = suggest([350, 10, 10, 90], azimuths_deg=[0, 10], beamwidths_deg=[20, 40],
                     eligible=[[True, True, False, True], [True]*4],
                     tunable=[False, False], loads=[2, 1, 4, 8])
    best = result["after"]
    assert best["rotation_deg"] == 0
    assert best["covered_indices"] == [[0, 1], [0, 1, 2]]
    assert best["loads"] == [3, 7]
    assert best["covered_clients"] == 3
    assert best["score"] == pytest.approx(2.5 + 0.4)


def test_demand_can_change_best_rotation():
    options = dict(azimuths_deg=[0, 180], beamwidths_deg=[180, 180], step_deg=90)
    targets = [45, 135, 225, 315]
    assert suggest(targets, **options)["after"]["rotation_deg"] == 0
    best = suggest(targets, loads=[4, 1, 1, 4], **options)["after"]
    assert best["rotation_deg"] == 90
    assert best["loads"] == [5, 5]


@pytest.mark.parametrize("options", [
    {"step_deg": 0}, {"imbalance_weight": -1}, {"loads": [-1]},
    {"eligible": [[]]}, {"tunable": []}, {"step_deg": float("nan")},
])
def test_invalid_sector_options(options):
    with pytest.raises(ValueError):
        suggest([0], azimuths_deg=[90], beamwidths_deg=[120], **options)
