"""Label-only metrics for ADR 0007 source tracking."""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np
from scipy.optimize import linear_sum_assignment

from aurora_web.inputs.source_tracking_v2_dataset import SourceLabelFramesV2


@dataclass(frozen=True)
class SourcePredictionFramesV2:
    activity: np.ndarray
    family: np.ndarray
    source_id: np.ndarray
    onset: np.ndarray
    offset: np.ndarray


@dataclass(frozen=True)
class SourceTrackingMetricsV2:
    source_count_accuracy: float
    activity_f1: float
    family_accuracy: float
    id_switches_per_minute: float
    track_purity: float
    track_fragmentation: float
    onset_f1: float
    offset_f1: float


class SourceTrackingLabelMetricsV2:
    """Evaluate predictions against frame-aligned labels without display data."""

    def __init__(self, activity_threshold: float = 0.5):
        self.activity_threshold = activity_threshold

    def oracle_prediction(self, labels: SourceLabelFramesV2) -> SourcePredictionFramesV2:
        return SourcePredictionFramesV2(
            activity=labels.active.copy(),
            family=labels.family.copy(),
            source_id=labels.source_id.copy(),
            onset=labels.onset.copy(),
            offset=labels.offset.copy(),
        )

    def evaluate(
        self,
        labels: SourceLabelFramesV2,
        prediction: SourcePredictionFramesV2,
    ) -> SourceTrackingMetricsV2:
        true_active = labels.active > 0.5
        pred_active_raw = prediction.activity > self.activity_threshold
        assignment = self._slot_assignment(true_active, pred_active_raw)
        pred = self._align_prediction(prediction, assignment, labels.active.shape)
        pred_active = pred.activity > self.activity_threshold

        return SourceTrackingMetricsV2(
            source_count_accuracy=self._source_count_accuracy(true_active, pred_active),
            activity_f1=self._binary_f1(true_active, pred_active),
            family_accuracy=self._family_accuracy(labels, pred, true_active, pred_active),
            id_switches_per_minute=self._id_switches_per_minute(labels, pred, true_active),
            track_purity=self._track_purity(labels, pred, pred_active),
            track_fragmentation=self._track_fragmentation(labels, pred, true_active, pred_active),
            onset_f1=self._binary_f1(labels.onset > 0.5, pred.onset > self.activity_threshold),
            offset_f1=self._binary_f1(labels.offset > 0.5, pred.offset > self.activity_threshold),
        )

    def _slot_assignment(
        self,
        true_active: np.ndarray,
        pred_active: np.ndarray,
    ) -> tuple[int, ...]:
        n_true = true_active.shape[1]
        n_pred = pred_active.shape[1]
        score = np.zeros((n_true, n_pred), dtype=np.float32)
        for i in range(n_true):
            for j in range(n_pred):
                score[i, j] = float(np.logical_and(true_active[:, i],
                                                   pred_active[:, j]).sum())
        rows, cols = linear_sum_assignment(-score)
        assignment = [-1] * n_true
        for row, col in zip(rows, cols):
            assignment[row] = int(col)
        return tuple(assignment)

    def _align_prediction(
        self,
        prediction: SourcePredictionFramesV2,
        assignment: tuple[int, ...],
        shape: tuple[int, int],
    ) -> SourcePredictionFramesV2:
        aligned_activity = np.zeros(shape, dtype=np.float32)
        aligned_family = np.full(shape, -1, dtype=np.int32)
        aligned_source_id = np.full(shape, -1, dtype=np.int32)
        aligned_onset = np.zeros(shape, dtype=np.float32)
        aligned_offset = np.zeros(shape, dtype=np.float32)

        for true_slot, pred_slot in enumerate(assignment):
            if pred_slot < 0 or pred_slot >= prediction.activity.shape[1]:
                continue
            aligned_activity[:, true_slot] = prediction.activity[:, pred_slot]
            aligned_family[:, true_slot] = prediction.family[:, pred_slot]
            aligned_source_id[:, true_slot] = prediction.source_id[:, pred_slot]
            aligned_onset[:, true_slot] = prediction.onset[:, pred_slot]
            aligned_offset[:, true_slot] = prediction.offset[:, pred_slot]

        return SourcePredictionFramesV2(
            activity=aligned_activity,
            family=aligned_family,
            source_id=aligned_source_id,
            onset=aligned_onset,
            offset=aligned_offset,
        )

    def _source_count_accuracy(
        self,
        true_active: np.ndarray,
        pred_active: np.ndarray,
    ) -> float:
        true_count = true_active.sum(axis=1)
        pred_count = pred_active.sum(axis=1)
        return float(np.mean(true_count == pred_count))

    def _binary_f1(self, true: np.ndarray, pred: np.ndarray) -> float:
        tp = float(np.logical_and(true, pred).sum())
        fp = float(np.logical_and(~true, pred).sum())
        fn = float(np.logical_and(true, ~pred).sum())
        den = 2.0 * tp + fp + fn
        return 1.0 if den == 0.0 else (2.0 * tp) / den

    def _family_accuracy(
        self,
        labels: SourceLabelFramesV2,
        prediction: SourcePredictionFramesV2,
        true_active: np.ndarray,
        pred_active: np.ndarray,
    ) -> float:
        mask = np.logical_and(true_active, pred_active)
        if not mask.any():
            return 1.0 if not true_active.any() else 0.0
        return float(np.mean(labels.family[mask] == prediction.family[mask]))

    def _id_switches_per_minute(
        self,
        labels: SourceLabelFramesV2,
        prediction: SourcePredictionFramesV2,
        true_active: np.ndarray,
    ) -> float:
        if len(labels.frame_times) < 2:
            return 0.0
        switches = 0
        for slot in range(true_active.shape[1]):
            active_ids = prediction.source_id[true_active[:, slot], slot]
            active_ids = active_ids[active_ids >= 0]
            if len(active_ids) > 1:
                switches += int(np.sum(active_ids[1:] != active_ids[:-1]))
        duration_min = max(float(labels.frame_times[-1] - labels.frame_times[0]) / 60.0,
                           1e-9)
        return switches / duration_min

    def _track_purity(
        self,
        labels: SourceLabelFramesV2,
        prediction: SourcePredictionFramesV2,
        pred_active: np.ndarray,
    ) -> float:
        purities = []
        for slot in range(pred_active.shape[1]):
            mask = pred_active[:, slot]
            if not mask.any():
                continue
            pred_ids = prediction.source_id[mask, slot]
            true_ids = labels.source_id[mask, slot]
            valid = np.logical_and(pred_ids >= 0, true_ids >= 0)
            if not valid.any():
                purities.append(0.0)
                continue
            purities.append(float(np.mean(pred_ids[valid] == true_ids[valid])))
        return float(np.mean(purities)) if purities else 1.0

    def _track_fragmentation(
        self,
        labels: SourceLabelFramesV2,
        prediction: SourcePredictionFramesV2,
        true_active: np.ndarray,
        pred_active: np.ndarray,
    ) -> float:
        fragments = []
        for slot in range(true_active.shape[1]):
            mask = true_active[:, slot]
            if not mask.any():
                continue
            ids = prediction.source_id[np.logical_and(mask, pred_active[:, slot]), slot]
            ids = set(int(i) for i in ids if i >= 0)
            fragments.append(max(0, len(ids) - 1))
        return float(np.mean(fragments)) if fragments else 0.0


class SourceTrackingBenchmarkV2:
    """Run deterministic label-only suites against a predictor object."""

    def __init__(self, metric: SourceTrackingLabelMetricsV2 | None = None):
        self.metric = metric or SourceTrackingLabelMetricsV2()

    def evaluate_examples(
        self,
        examples,
        predictor,
    ) -> dict[str, SourceTrackingMetricsV2]:
        results = {}
        for example in examples:
            results[f"{example.suite}:{example.seed}"] = self.metric.evaluate(
                example.labels, predictor.predict(example))
        return results
