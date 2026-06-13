"""Label-only metric tests for ADR 0007."""

import numpy as np

from aurora_web.inputs.source_tracking_v2_dataset import (
    SourceTrackingDatasetConfigV2,
    SourceTrackingDatasetV2,
)
from aurora_web.inputs.source_tracking_v2_metrics import (
    SourcePredictionFramesV2,
    SourceTrackingLabelMetricsV2,
)


class TestSourceTrackingLabelMetricsV2:
    def test_oracle_prediction_scores_perfectly(self):
        ds = SourceTrackingDatasetV2(SourceTrackingDatasetConfigV2(duration_s=4.0))
        ex = ds.build_duo_unison_hard(("drum_lo", "ping"), seed=44)
        metric = SourceTrackingLabelMetricsV2()

        scores = metric.evaluate(ex.labels, metric.oracle_prediction(ex.labels))

        assert scores.source_count_accuracy == 1.0
        assert scores.activity_f1 == 1.0
        assert scores.family_accuracy == 1.0
        assert scores.id_switches_per_minute == 0.0
        assert scores.track_purity == 1.0
        assert scores.track_fragmentation == 0.0
        assert scores.onset_f1 == 1.0
        assert scores.offset_f1 == 1.0

    def test_id_switches_and_fragmentation_are_label_metrics(self):
        ds = SourceTrackingDatasetV2(SourceTrackingDatasetConfigV2(duration_s=4.0))
        ex = ds.build_single_30s_all_families("voice", seed=55)
        metric = SourceTrackingLabelMetricsV2()
        pred = metric.oracle_prediction(ex.labels)

        switched_id = pred.source_id.copy()
        active = ex.labels.active[:, 0] > 0.5
        active_idx = np.where(active)[0]
        if len(active_idx) > 4:
            switched_id[active_idx[len(active_idx) // 2:], 0] = 99
        changed = SourcePredictionFramesV2(
            activity=pred.activity,
            family=pred.family,
            source_id=switched_id,
            onset=pred.onset,
            offset=pred.offset,
        )

        scores = metric.evaluate(ex.labels, changed)

        assert scores.activity_f1 == 1.0
        assert scores.id_switches_per_minute > 0.0
        assert scores.track_fragmentation >= 1.0
        assert scores.track_purity < 1.0

    def test_missing_source_reduces_count_accuracy_and_f1(self):
        ds = SourceTrackingDatasetV2(SourceTrackingDatasetConfigV2(duration_s=4.0))
        ex = ds.build_duo_unison_hard(("drum_hi", "guitar"), seed=66)
        metric = SourceTrackingLabelMetricsV2()
        pred = metric.oracle_prediction(ex.labels)

        dropped = SourcePredictionFramesV2(
            activity=pred.activity.copy(),
            family=pred.family.copy(),
            source_id=pred.source_id.copy(),
            onset=pred.onset.copy(),
            offset=pred.offset.copy(),
        )
        dropped.activity[:, 1] = 0.0
        dropped.source_id[:, 1] = -1

        scores = metric.evaluate(ex.labels, dropped)

        assert scores.source_count_accuracy < 1.0
        assert scores.activity_f1 < 1.0
