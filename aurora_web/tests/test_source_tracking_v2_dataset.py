"""Label-only synthetic data tests for ADR 0007."""

import numpy as np

from aurora_web.inputs.source_tracking_v2_dataset import (
    SourceTrackingDatasetConfigV2,
    SourceTrackingDatasetV2,
)


class TestSourceTrackingDatasetV2:
    def test_single_family_has_frame_aligned_labels(self):
        ds = SourceTrackingDatasetV2(SourceTrackingDatasetConfigV2(duration_s=4.0))

        ex = ds.build_single_30s_all_families("blow", seed=11)

        assert ex.suite == "single_30s_all_families"
        assert ex.audio.dtype == np.float32
        assert ex.labels.active.shape == ex.labels.family.shape
        assert ex.labels.active.shape[1] == ds.config.max_sources
        assert ex.labels.active[:, 0].sum() > 0
        active_families = set(ex.labels.family[ex.labels.active > 0.5].tolist())
        assert active_families == {ds.FAMILY_TO_INDEX["blow"]}

    def test_unison_hard_pair_has_two_sources_active_together(self):
        ds = SourceTrackingDatasetV2(SourceTrackingDatasetConfigV2(duration_s=5.0))

        ex = ds.build_duo_unison_hard(("drum_lo", "ping"), seed=22)

        simultaneous = (ex.labels.active[:, 0] > 0.5) & (ex.labels.active[:, 1] > 0.5)
        assert simultaneous.any()
        assert ds.FAMILY_TO_INDEX["drum_lo"] in ex.labels.family
        assert ds.FAMILY_TO_INDEX["ping"] in ex.labels.family

    def test_sequential_handoff_uses_distinct_source_ids(self):
        ds = SourceTrackingDatasetV2(SourceTrackingDatasetConfigV2(duration_s=4.0))

        ex = ds.build_sequential_handoff(seed=33, n_sources=3)

        ids = sorted(set(ex.labels.source_id[ex.labels.source_id >= 0].tolist()))
        assert ids == [0, 1, 2]
        assert ex.audio.shape[0] == int(90.0 * ds.config.sample_rate)

    def test_seed_partitions_are_deterministic_and_disjoint(self):
        ds = SourceTrackingDatasetV2()

        assert ds.suite_seeds("train", 3) == (0, 1, 2)
        assert ds.suite_seeds("validation", 3) == (100000, 100001, 100002)
        assert set(ds.suite_seeds("train", 3)).isdisjoint(
            ds.suite_seeds("test", 3))
