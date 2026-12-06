"""The dialogue area follows the shape of the window: the speech bubble climbs on a wider picture."""
from __future__ import annotations

import numpy as np
from test_stage2 import make, noise, step

from wortfang.region import DEFAULT, Profiles, Region, fit_region, region_fit


def test_5_4_keeps_the_measured_default_and_16_9_reaches_the_name_plate():
    assert fit_region("PetitPlanet.exe", 1.25) == Region(0.16, 0.75, 0.68, 0.24)
    r = fit_region("petitplanet.exe", 16 / 9)
    assert r.y == 0.64 and r.y + r.h <= 0.99 + 1e-6 and r.x == DEFAULT[0] and r.w == DEFAULT[2]
    assert r.y < 0.674                                  # the name plate of the 16:9 bubble starts at 0.674


def test_in_between_it_is_interpolated_below_5_4_it_stays_and_beyond_16_9_it_keeps_climbing_to_a_floor():
    mid = fit_region("petitplanet.exe", 1.5)
    assert 0.64 < mid.y < 0.75
    assert fit_region("petitplanet.exe", 1.0).y == 0.75
    wide = fit_region("petitplanet.exe", 21 / 9)
    assert 0.45 <= wide.y < 0.64
    assert fit_region("petitplanet.exe", 10.0).y == 0.45


def test_games_without_shape_measurements_have_no_fit(tmp_path):
    assert fit_region("xdt.exe", 16 / 9) is None
    assert region_fit("xdt.exe", Profiles(tmp_path / "p.json")) is None


def test_a_saved_area_of_the_player_wins_over_the_shape_presets(tmp_path):
    prof = Profiles(tmp_path / "p.json")
    assert region_fit("PetitPlanet.exe", prof) is not None
    prof.save("PetitPlanet.exe", Region(0.2, 0.7, 0.6, 0.3))
    assert region_fit("PetitPlanet.exe", prof) is None


def test_the_pipeline_takes_the_area_for_the_window_shape_and_follows_a_resize(tmp_path):
    p = make(fit=lambda a: fit_region("petitplanet.exe", a))
    p.source.image = np.zeros((1024, 1280, 3), np.uint8) + noise(1)[:1, :1]
    step(p, 0)
    assert p.region.y == 0.75
    p.source.image = np.zeros((1080, 1920, 3), np.uint8) + noise(1)[:1, :1]
    step(p, 0)
    assert p.region.y == 0.64
    step(p, 0)
    assert p.region.y == 0.64


def test_without_a_fit_the_given_area_stays():
    p = make(region=Region(0.1, 0.5, 0.5, 0.4))
    p.source.image = np.zeros((1080, 1920, 3), np.uint8)
    step(p, 0)
    assert p.region == Region(0.1, 0.5, 0.5, 0.4)
