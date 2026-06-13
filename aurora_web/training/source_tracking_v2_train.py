"""Train ADR 0007 attention-only source-label trackers.

This runner uses deterministic synthetic audio as its supervision source.  The
labels come from the generator, not from display rows or signal-grid metrics.
"""

from __future__ import annotations

import argparse
import json
import time
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Sequence

import numpy as np

from aurora_web.inputs.music_analyzer_v2 import SourceDiscoveryV2
from aurora_web.inputs.source_tracking_v2_dataset import (
    SourceLabelFramesV2,
    SourceTrackingDatasetConfigV2,
    SourceTrackingDatasetV2,
    SourceTrackingExampleV2,
)
from aurora_web.inputs.source_tracking_v2_metrics import (
    SourcePredictionFramesV2,
    SourceTrackingLabelMetricsV2,
    SourceTrackingMetricsV2,
)
from aurora_web.models.source_tracking_attention_v2 import (
    DualPathTransformerConfigV2,
    DualPathTransformerSourceTrackerV2,
    HAVE_TORCH,
    PerceiverIOConfigV2,
    PerceiverIOSourceTrackerV2,
    SlotAttentionTransformerConfigV2,
    SlotAttentionTransformerSourceTrackerV2,
    SourceTrackingHungarianLossV2,
)

if HAVE_TORCH:  # pragma: no cover - import guard is environment-dependent
    import torch
else:  # pragma: no cover
    torch = None


@dataclass(frozen=True)
class SourceTrackingTrainingConfigV2:
    model: str = "dual_path"
    seed: int = 7
    epochs: int = 2
    train_examples: int = 140
    validation_examples: int = 35
    test_examples: int = 35
    sequence_length: int = 8
    train_sequences_per_example: int = 1
    eval_sequences_per_example: int = 1
    batch_size: int = 4
    learning_rate: float = 3e-4
    activity_pos_weight: float = 2.0
    onset_pos_weight: float = 4.0
    offset_pos_weight: float = 4.0
    temporal_identity_weight: float = 0.25
    contrastive_identity_weight: float = 0.25
    source_id_weight: float = 1.0
    duration_s: float = 30.0
    context_seconds: float = 30.0
    max_sources: int = 5
    identity_dim: int = 8
    model_dim: int = 64
    heads: int = 4
    chunk_size: int = 128
    chunk_hop: int = 64
    intra_layers: int = 1
    inter_layers: int = 1
    perceiver_latents: int = 32
    perceiver_layers: int = 1
    slot_encoder_layers: int = 1
    slot_iterations: int = 2
    device: str = "cpu"
    output_root: str = "runs/source_tracking_v2"


@dataclass(frozen=True)
class SourceTrackingFeatureCacheV2:
    example: SourceTrackingExampleV2
    frames: np.ndarray


class SourceTrackingExampleFactoryV2:
    """Build deterministic train, validation, and test examples."""

    def __init__(self, dataset: SourceTrackingDatasetV2):
        self.dataset = dataset

    def build_split(
        self,
        split: str,
        count: int,
    ) -> list[SourceTrackingExampleV2]:
        seeds = self.dataset.suite_seeds(split, count)
        return [self._build_one(i, seed) for i, seed in enumerate(seeds)]

    def _build_one(self, index: int, seed: int) -> SourceTrackingExampleV2:
        suite = index % 7
        if suite == 0:
            family = self.dataset.FAMILY_NAMES[index % (len(self.dataset.FAMILY_NAMES) - 1)]
            return self.dataset.build_single_30s_all_families(family, seed)
        if suite == 1:
            pair = self.dataset.HARD_PAIRS[index % len(self.dataset.HARD_PAIRS)]
            return self.dataset.build_duo_interleaved_hard(pair, seed)
        if suite == 2:
            pair = self.dataset.HARD_PAIRS[index % len(self.dataset.HARD_PAIRS)]
            return self.dataset.build_duo_unison_hard(pair, seed)
        if suite == 3:
            return self.dataset.build_trio_interleaved(seed)
        if suite == 4:
            return self.dataset.build_trio_unison(seed)
        if suite == 5:
            return self.dataset.build_noise_silence_decay(seed)
        return self.dataset.build_sequential_handoff(seed, n_sources=3)


class SourceTrackingFeatureExtractorV2:
    """Extract the same 40-band frames that ``SourceDiscoveryV2`` streams."""

    def __init__(
        self,
        sample_rate: int,
        max_sources: int,
        n_families: int,
        identity_dim: int,
    ):
        self.sample_rate = sample_rate
        self.max_sources = max_sources
        self.n_families = n_families
        self.identity_dim = identity_dim

    def extract(self, example: SourceTrackingExampleV2) -> SourceTrackingFeatureCacheV2:
        discovery = SourceDiscoveryV2(
            sample_rate=self.sample_rate,
            max_sources=self.max_sources,
            n_families=self.n_families,
            identity_dim=self.identity_dim,
        )
        n_frames = example.labels.active.shape[0]
        frames = np.zeros((n_frames, SourceDiscoveryV2.F), dtype=np.float32)
        for frame_idx in range(n_frames):
            start = frame_idx * SourceDiscoveryV2.HOP
            end = start + SourceDiscoveryV2.HOP
            hop = np.zeros(SourceDiscoveryV2.HOP, dtype=np.float32)
            chunk = example.audio[start:end]
            hop[:len(chunk)] = chunk
            frames[frame_idx] = discovery._append_hop(hop)
        return SourceTrackingFeatureCacheV2(example=example, frames=frames)


class SourceTrackingSequenceSamplerV2:
    """Choose deterministic contiguous label-frame sequences."""

    def __init__(self, seed: int):
        self.seed = seed

    def sample(
        self,
        labels: SourceLabelFramesV2,
        count: int,
        sequence_length: int,
        salt: int,
    ) -> list[np.ndarray]:
        rng = np.random.default_rng(self.seed + salt)
        interesting = np.where(
            np.logical_or.reduce((
                labels.active.any(axis=1),
                labels.onset.any(axis=1),
                labels.offset.any(axis=1),
            ))
        )[0]
        sequences = []
        max_start = max(0, labels.active.shape[0] - sequence_length)
        for i in range(count):
            use_interesting = len(interesting) > 0 and (i == 0 or rng.random() < 0.75)
            if use_interesting:
                anchor = int(rng.choice(interesting))
                start = anchor - int(rng.integers(0, sequence_length))
            else:
                start = int(rng.integers(0, max_start + 1))
            start = max(0, min(max_start, start))
            sequences.append(np.arange(start, start + sequence_length, dtype=np.int64))
        return sequences

class SourceTrackingBatchBuilderV2:
    """Build tensors for frame-endpoint training."""

    def __init__(
        self,
        config: SourceTrackingTrainingConfigV2,
        n_families: int,
        device,
    ):
        self.config = config
        self.n_families = n_families
        self.device = device
        self.context_frames = max(1, int(round(
            config.context_seconds
            / (SourceDiscoveryV2.HOP / SourceTrackingDatasetConfigV2.sample_rate)
        )))

    def build(
        self,
        items: Sequence[tuple[SourceTrackingFeatureCacheV2, int]],
    ) -> dict[str, object]:
        frames = np.zeros(
            (len(items), self.context_frames, SourceDiscoveryV2.F),
            dtype=np.float32,
        )
        activity = np.zeros(
            (len(items), self.config.max_sources),
            dtype=np.float32,
        )
        family = np.zeros(
            (len(items), self.config.max_sources),
            dtype=np.int64,
        )
        onset = np.zeros_like(activity)
        offset = np.zeros_like(activity)
        identity = np.zeros(
            (len(items), self.config.max_sources, self.config.identity_dim),
            dtype=np.float32,
        )
        source_id = np.zeros(
            (len(items), self.config.max_sources),
            dtype=np.int64,
        )
        previous_activity = np.zeros_like(activity)
        previous_family_logits = np.zeros(
            (len(items), self.config.max_sources, self.n_families),
            dtype=np.float32,
        )
        previous_identity = np.zeros_like(identity)
        previous_confidence = np.zeros_like(activity)

        for row, (cache, frame_idx) in enumerate(items):
            self._fill_context(frames[row], cache.frames, frame_idx)
            labels = cache.example.labels
            activity[row] = labels.active[frame_idx]
            family[row] = np.maximum(labels.family[frame_idx], 0)
            source_id[row] = np.maximum(labels.source_id[frame_idx], 0)
            onset[row] = labels.onset[frame_idx]
            offset[row] = labels.offset[frame_idx]
            self._fill_identity(identity[row], labels.source_id[frame_idx])
            prev_idx = max(0, frame_idx - 1)
            previous_activity[row] = labels.active[prev_idx]
            self._fill_previous_family(
                previous_family_logits[row],
                labels.family[prev_idx],
                labels.active[prev_idx],
            )
            self._fill_identity(previous_identity[row], labels.source_id[prev_idx])
            previous_confidence[row] = previous_activity[row]

        return {
            "frames": torch.as_tensor(frames, device=self.device),
            "previous_activity": torch.as_tensor(previous_activity, device=self.device),
            "previous_family_logits": torch.as_tensor(
                previous_family_logits, device=self.device),
            "previous_identity": torch.as_tensor(previous_identity, device=self.device),
            "previous_confidence": torch.as_tensor(
                previous_confidence, device=self.device),
            "target": {
                "activity": torch.as_tensor(activity, device=self.device),
                "family": torch.as_tensor(family, device=self.device),
                "source_id": torch.as_tensor(source_id, device=self.device),
                "onset": torch.as_tensor(onset, device=self.device),
                "offset": torch.as_tensor(offset, device=self.device),
                "identity": torch.as_tensor(identity, device=self.device),
            },
        }

    def subset_labels(
        self,
        labels: SourceLabelFramesV2,
        indices: np.ndarray,
    ) -> SourceLabelFramesV2:
        return SourceLabelFramesV2(
            active=labels.active[indices].copy(),
            onset=labels.onset[indices].copy(),
            offset=labels.offset[indices].copy(),
            family=labels.family[indices].copy(),
            source_id=labels.source_id[indices].copy(),
            frame_times=labels.frame_times[indices].copy(),
        )

    def _fill_context(
        self,
        dest: np.ndarray,
        frames: np.ndarray,
        frame_idx: int,
    ) -> None:
        start = max(0, frame_idx - self.context_frames + 1)
        window = frames[start:frame_idx + 1]
        dest[-len(window):] = window

    def _fill_identity(
        self,
        dest: np.ndarray,
        source_ids: np.ndarray,
    ) -> None:
        for slot, source_id in enumerate(source_ids):
            if source_id >= 0 and source_id < self.config.identity_dim:
                dest[slot, int(source_id)] = 1.0

    def _fill_previous_family(
        self,
        dest: np.ndarray,
        families: np.ndarray,
        active: np.ndarray,
    ) -> None:
        for slot, family in enumerate(families):
            if active[slot] > 0.5 and 0 <= family < self.n_families:
                dest[slot, int(family)] = 1.0


class SourceTrackingTrainerV2:
    """End-to-end training, evaluation, and artifact writing."""

    def __init__(self, config: SourceTrackingTrainingConfigV2):
        if not HAVE_TORCH:
            raise ImportError(
                "PyTorch is required for source tracking V2 training. "
                "Install the source-tracking optional dependency or torch."
            )
        self.config = config
        torch.manual_seed(config.seed)
        np.random.seed(config.seed)
        self.dataset = SourceTrackingDatasetV2(SourceTrackingDatasetConfigV2(
            duration_s=config.duration_s,
            max_sources=config.max_sources,
        ))
        self.n_families = len(self.dataset.FAMILY_NAMES)
        self.device = self._resolve_device()
        self.example_factory = SourceTrackingExampleFactoryV2(self.dataset)
        self.extractor = SourceTrackingFeatureExtractorV2(
            sample_rate=SourceTrackingDatasetConfigV2.sample_rate,
            max_sources=config.max_sources,
            n_families=self.n_families,
            identity_dim=config.identity_dim,
        )
        self.sampler = SourceTrackingSequenceSamplerV2(config.seed)
        self.batch_builder = SourceTrackingBatchBuilderV2(
            config, self.n_families, self.device)
        self.metric = SourceTrackingLabelMetricsV2()
        self.model = self._build_model().to(self.device)
        self.loss_fn = None
        self.optimizer = torch.optim.AdamW(
            self.model.parameters(), lr=config.learning_rate)

    def run(self) -> dict[str, object]:
        output_dir = self._make_output_dir()
        splits = self._build_splits()
        self.loss_fn = self._build_loss_fn(splits["train"])

        history = []
        for epoch in range(self.config.epochs):
            train_loss = self._train_epoch(splits["train"], epoch)
            validation = self.evaluate(splits["validation"], "validation")
            row = {
                "epoch": epoch + 1,
                "train_loss": train_loss,
                "validation": validation,
            }
            history.append(row)
            print(json.dumps(row, sort_keys=True), flush=True)

        best_threshold = self._tune_activity_threshold(splits["validation"])
        self.metric = SourceTrackingLabelMetricsV2(best_threshold)
        final_metrics = {
            "train": self.evaluate(splits["train"], "train"),
            "validation": self.evaluate(splits["validation"], "validation"),
            "test": self.evaluate(splits["test"], "test"),
        }
        payload = {
            "config": asdict(self.config),
            "context_frames": self.batch_builder.context_frames,
            "families": self.dataset.FAMILY_NAMES,
            "family_class_weight": self._family_class_weight_payload(),
            "model_parameters": self._count_parameters(),
            "device": str(self.device),
            "torch_version": torch.__version__,
            "activity_threshold": best_threshold,
            "history": history,
            "metrics": final_metrics,
        }
        self._write_artifacts(output_dir, payload)
        print(json.dumps({"output_dir": str(output_dir), "metrics": final_metrics},
                         sort_keys=True), flush=True)
        return payload

    def evaluate(
        self,
        caches: Sequence[SourceTrackingFeatureCacheV2],
        split: str,
    ) -> dict[str, object]:
        self.model.eval()
        metrics: list[SourceTrackingMetricsV2] = []
        losses = []
        by_suite: dict[str, dict[str, list]] = {}
        with torch.no_grad():
            for cache_idx, cache in enumerate(caches):
                sequences = self.sampler.sample(
                    cache.example.labels,
                    self.config.eval_sequences_per_example,
                    self.config.sequence_length,
                    salt=self._split_salt(split) + cache_idx,
                )
                for indices in sequences:
                    predictions, loss = self._predict_indices(cache, indices)
                    labels = self.batch_builder.subset_labels(
                        cache.example.labels, indices)
                    suite_metric = self.metric.evaluate(labels, predictions)
                    metrics.append(suite_metric)
                    losses.append(loss)
                    suite_bucket = by_suite.setdefault(
                        cache.example.suite, {"metrics": [], "losses": []})
                    suite_bucket["metrics"].append(suite_metric)
                    suite_bucket["losses"].append(loss)
        summary = self._summarize_metrics(metrics, losses)
        summary["by_suite"] = {
            suite: self._summarize_metrics(bucket["metrics"], bucket["losses"])
            for suite, bucket in sorted(by_suite.items())
        }
        return summary

    def _train_epoch(
        self,
        caches: Sequence[SourceTrackingFeatureCacheV2],
        epoch: int,
    ) -> float:
        self.model.train()
        sequences = self._training_sequences(caches, epoch)
        rng = np.random.default_rng(self.config.seed + 10_000 + epoch)
        rng.shuffle(sequences)
        losses = []
        for start in range(0, len(sequences), self.config.batch_size):
            batch_sequences = sequences[start:start + self.config.batch_size]
            flat_items = [
                (cache, int(frame_idx))
                for cache, indices in batch_sequences
                for frame_idx in indices
            ]
            batch = self.batch_builder.build(flat_items)
            self.optimizer.zero_grad(set_to_none=True)
            output = self.model(
                batch["frames"],
                previous_activity=batch["previous_activity"],
                previous_family_logits=batch["previous_family_logits"],
                previous_identity=batch["previous_identity"],
                previous_confidence=batch["previous_confidence"],
            )
            loss_parts = self.loss_fn.sequence_losses(
                output,
                batch["target"],
                (len(batch_sequences), self.config.sequence_length),
            )
            loss_parts["total"].backward()
            self.optimizer.step()
            losses.append(float(loss_parts["total"].detach().cpu()))
        return float(np.mean(losses)) if losses else 0.0

    def _predict_indices(
        self,
        cache: SourceTrackingFeatureCacheV2,
        indices: np.ndarray,
    ) -> tuple[SourcePredictionFramesV2, float]:
        activities = []
        families = []
        source_ids = []
        onsets = []
        offsets = []
        losses = []
        for start in range(0, len(indices), self.config.batch_size):
            frame_indices = indices[start:start + self.config.batch_size]
            items = [(cache, int(i)) for i in frame_indices]
            batch = self.batch_builder.build(items)
            output = self.model(
                batch["frames"],
                previous_activity=batch["previous_activity"],
                previous_family_logits=batch["previous_family_logits"],
                previous_identity=batch["previous_identity"],
                previous_confidence=batch["previous_confidence"],
            )
            loss_parts = self.loss_fn(output, batch["target"])
            losses.append(float(loss_parts["total"].detach().cpu()))
            activity = torch.sigmoid(output["activity_logits"]).detach().cpu().numpy()
            family = output["family_logits"].detach().argmax(dim=-1).cpu().numpy()
            onset = torch.sigmoid(output["onset_logits"]).detach().cpu().numpy()
            offset = torch.sigmoid(output["offset_logits"]).detach().cpu().numpy()
            pred_source_id = (
                output["source_id_logits"]
                .detach()
                .argmax(dim=-1)
                .cpu()
                .numpy()
                .astype(np.int32)
            )
            pred_source_id[activity <= self.metric.activity_threshold] = -1
            activities.append(activity.astype(np.float32))
            families.append(family.astype(np.int32))
            source_ids.append(pred_source_id)
            onsets.append(onset.astype(np.float32))
            offsets.append(offset.astype(np.float32))
        return (
            SourcePredictionFramesV2(
                activity=np.concatenate(activities, axis=0),
                family=np.concatenate(families, axis=0),
                source_id=np.concatenate(source_ids, axis=0),
                onset=np.concatenate(onsets, axis=0),
                offset=np.concatenate(offsets, axis=0),
            ),
            float(np.mean(losses)) if losses else 0.0,
        )

    def _training_sequences(
        self,
        caches: Sequence[SourceTrackingFeatureCacheV2],
        epoch: int,
    ) -> list[tuple[SourceTrackingFeatureCacheV2, np.ndarray]]:
        sequences = []
        for cache_idx, cache in enumerate(caches):
            sampled = self.sampler.sample(
                cache.example.labels,
                self.config.train_sequences_per_example,
                self.config.sequence_length,
                salt=epoch * 1_000 + cache_idx,
            )
            sequences.extend((cache, indices) for indices in sampled)
        return sequences

    def _build_splits(self) -> dict[str, list[SourceTrackingFeatureCacheV2]]:
        counts = {
            "train": self.config.train_examples,
            "validation": self.config.validation_examples,
            "test": self.config.test_examples,
        }
        splits = {}
        for split, count in counts.items():
            examples = self.example_factory.build_split(split, count)
            splits[split] = [self.extractor.extract(example) for example in examples]
        return splits

    def _build_loss_fn(
        self,
        train_caches: Sequence[SourceTrackingFeatureCacheV2],
    ):
        family_weights = self._family_class_weights(train_caches)
        return SourceTrackingHungarianLossV2(
            activity_pos_weight=self.config.activity_pos_weight,
            onset_pos_weight=self.config.onset_pos_weight,
            offset_pos_weight=self.config.offset_pos_weight,
            temporal_identity_weight=self.config.temporal_identity_weight,
            contrastive_identity_weight=self.config.contrastive_identity_weight,
            source_id_weight=self.config.source_id_weight,
            family_class_weight=family_weights,
        ).to(self.device)

    def _family_class_weights(
        self,
        train_caches: Sequence[SourceTrackingFeatureCacheV2],
    ) -> np.ndarray:
        counts = np.ones(self.n_families, dtype=np.float32)
        for cache in train_caches:
            labels = cache.example.labels
            families = labels.family[labels.active > 0.5]
            for family in families:
                if family >= 0:
                    counts[int(family)] += 1.0
        weights = counts.sum() / (len(counts) * counts)
        weights = weights / np.mean(weights)
        return np.clip(weights, 0.25, 4.0).astype(np.float32)

    def _family_class_weight_payload(self) -> list[float]:
        if self.loss_fn is None or self.loss_fn.family_class_weight is None:
            return []
        return [
            float(v)
            for v in self.loss_fn.family_class_weight.detach().cpu().numpy().tolist()
        ]

    def _tune_activity_threshold(
        self,
        validation_caches: Sequence[SourceTrackingFeatureCacheV2],
    ) -> float:
        original_metric = self.metric
        best_threshold = original_metric.activity_threshold
        best_score = -float("inf")
        for threshold in np.linspace(0.2, 0.8, 13):
            self.metric = SourceTrackingLabelMetricsV2(float(threshold))
            metrics = self.evaluate(validation_caches, "validation")
            activity_f1 = float(metrics["activity_f1"])
            source_count_accuracy = float(metrics["source_count_accuracy"])
            track_purity = float(metrics["track_purity"])
            score = (
                2.0 * activity_f1
                + source_count_accuracy
                + (0.1 * track_purity if activity_f1 >= 0.2 else 0.0)
            )
            if score > best_score:
                best_score = score
                best_threshold = float(threshold)
        self.metric = original_metric
        return best_threshold

    def _build_model(self):
        common = {
            "max_sources": self.config.max_sources,
            "n_families": self.n_families,
            "identity_dim": self.config.identity_dim,
            "model_dim": self.config.model_dim,
            "heads": self.config.heads,
        }
        if self.config.model == "dual_path":
            return DualPathTransformerSourceTrackerV2(DualPathTransformerConfigV2(
                **common,
                chunk_size=self.config.chunk_size,
                chunk_hop=self.config.chunk_hop,
                intra_layers=self.config.intra_layers,
                inter_layers=self.config.inter_layers,
            ))
        if self.config.model == "perceiver":
            return PerceiverIOSourceTrackerV2(PerceiverIOConfigV2(
                **common,
                n_latents=self.config.perceiver_latents,
                latent_layers=self.config.perceiver_layers,
            ))
        if self.config.model == "slot_attention":
            return SlotAttentionTransformerSourceTrackerV2(
                SlotAttentionTransformerConfigV2(
                    **common,
                    encoder_layers=self.config.slot_encoder_layers,
                    slot_iterations=self.config.slot_iterations,
                ))
        raise ValueError(f"unknown model {self.config.model!r}")

    def _resolve_device(self):
        requested = self.config.device
        if requested == "auto":
            if torch.cuda.is_available():
                return torch.device("cuda")
            if hasattr(torch.backends, "mps") and torch.backends.mps.is_available():
                return torch.device("mps")
            return torch.device("cpu")
        return torch.device(requested)

    def _make_output_dir(self) -> Path:
        stamp = time.strftime("%Y%m%d-%H%M%S")
        output_dir = Path(self.config.output_root) / stamp
        output_dir.mkdir(parents=True, exist_ok=False)
        return output_dir

    def _write_artifacts(self, output_dir: Path, payload: dict[str, object]) -> None:
        (output_dir / "metrics.json").write_text(
            json.dumps(payload, indent=2, sort_keys=True) + "\n")
        torch.save({
            "model_state_dict": self.model.state_dict(),
            "config": asdict(self.config),
            "families": self.dataset.FAMILY_NAMES,
            "context_frames": self.batch_builder.context_frames,
        }, output_dir / "checkpoint.pt")

    def _summarize_metrics(
        self,
        metrics: Sequence[SourceTrackingMetricsV2],
        losses: Sequence[float],
    ) -> dict[str, float]:
        values = {
            "loss": float(np.mean(losses)) if losses else 0.0,
        }
        for field in SourceTrackingMetricsV2.__dataclass_fields__:
            values[field] = float(np.mean([getattr(m, field) for m in metrics]))
        return values

    def _split_salt(self, split: str) -> int:
        return {"train": 20_000, "validation": 40_000, "test": 60_000}[split]

    def _count_parameters(self) -> int:
        return int(sum(p.numel() for p in self.model.parameters()))


class SourceTrackingTrainingCliV2:
    """Argument parser for ``python -m`` training runs."""

    @staticmethod
    def parse(argv: Sequence[str] | None = None) -> SourceTrackingTrainingConfigV2:
        parser = argparse.ArgumentParser(
            description="Train ADR 0007 attention-only source tracking models.")
        parser.add_argument("--model", choices=("dual_path", "perceiver", "slot_attention"),
                            default=SourceTrackingTrainingConfigV2.model)
        parser.add_argument("--seed", type=int, default=SourceTrackingTrainingConfigV2.seed)
        parser.add_argument("--epochs", type=int, default=SourceTrackingTrainingConfigV2.epochs)
        parser.add_argument("--train-examples", type=int,
                            default=SourceTrackingTrainingConfigV2.train_examples)
        parser.add_argument("--validation-examples", type=int,
                            default=SourceTrackingTrainingConfigV2.validation_examples)
        parser.add_argument("--test-examples", type=int,
                            default=SourceTrackingTrainingConfigV2.test_examples)
        parser.add_argument("--sequence-length", type=int,
                            default=SourceTrackingTrainingConfigV2.sequence_length)
        parser.add_argument("--train-sequences-per-example", type=int,
                            default=SourceTrackingTrainingConfigV2.train_sequences_per_example)
        parser.add_argument("--eval-sequences-per-example", type=int,
                            default=SourceTrackingTrainingConfigV2.eval_sequences_per_example)
        parser.add_argument("--batch-size", type=int,
                            default=SourceTrackingTrainingConfigV2.batch_size)
        parser.add_argument("--learning-rate", type=float,
                            default=SourceTrackingTrainingConfigV2.learning_rate)
        parser.add_argument("--activity-pos-weight", type=float,
                            default=SourceTrackingTrainingConfigV2.activity_pos_weight)
        parser.add_argument("--onset-pos-weight", type=float,
                            default=SourceTrackingTrainingConfigV2.onset_pos_weight)
        parser.add_argument("--offset-pos-weight", type=float,
                            default=SourceTrackingTrainingConfigV2.offset_pos_weight)
        parser.add_argument("--temporal-identity-weight", type=float,
                            default=SourceTrackingTrainingConfigV2.temporal_identity_weight)
        parser.add_argument("--contrastive-identity-weight", type=float,
                            default=SourceTrackingTrainingConfigV2.contrastive_identity_weight)
        parser.add_argument("--source-id-weight", type=float,
                            default=SourceTrackingTrainingConfigV2.source_id_weight)
        parser.add_argument("--duration-s", type=float,
                            default=SourceTrackingTrainingConfigV2.duration_s)
        parser.add_argument("--context-seconds", type=float,
                            default=SourceTrackingTrainingConfigV2.context_seconds)
        parser.add_argument("--model-dim", type=int,
                            default=SourceTrackingTrainingConfigV2.model_dim)
        parser.add_argument("--heads", type=int,
                            default=SourceTrackingTrainingConfigV2.heads)
        parser.add_argument("--device", default=SourceTrackingTrainingConfigV2.device)
        parser.add_argument("--output-root",
                            default=SourceTrackingTrainingConfigV2.output_root)
        args = parser.parse_args(argv)
        return SourceTrackingTrainingConfigV2(**vars(args))

    @staticmethod
    def main(argv: Sequence[str] | None = None) -> int:
        config = SourceTrackingTrainingCliV2.parse(argv)
        SourceTrackingTrainerV2(config).run()
        return 0


if __name__ == "__main__":
    raise SystemExit(SourceTrackingTrainingCliV2.main())
