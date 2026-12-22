"""Tests of the built-in hsv1-nuclei module (run by `recap modules test hsv1-nuclei`)."""

from recap.modules.testing import load_module_under_test, synthetic_context


def test_pipeline_counts_the_synthetic_image():
    module = load_module_under_test()
    ctx = synthetic_context(with_results=False)
    res = module.pipelines["count"].run(ctx)
    assert len(res.table) == 4 and int(res.table.icp8_pos.sum()) == 1


def test_the_one_report_of_the_nuclei_and_their_infection():
    module = load_module_under_test()
    assert list(module.analyses) == ["infection_summary"]  # (recap 7: sizes and ICP8+ fractions are in it)
    ctx = synthetic_context()
    numbers, table = module.analyses["infection_summary"].run(ctx)
    assert numbers["nuclei"] == 4 and numbers["icp8_pos"] == 1 and numbers["pct_icp8_pos"] == 25.0
    assert numbers["area_p50_px"] > 500 and 0 <= numbers["median_icp8_area_fraction"] <= 1
    assert list(table.columns) == ["label", "area_px", "icp8_pos", "icp8_area_fraction"] and len(table) == 4
    assert table.icp8_area_fraction.max() > 0.5
    numbers, none_left = module.analyses["infection_summary"].run(ctx, min_area=10**6)
    assert len(none_left) == 0 and numbers["nuclei"] == 0 and numbers["area_p50_px"] is None
