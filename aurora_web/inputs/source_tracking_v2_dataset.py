"""Synthetic label-only datasets for ADR 0007 source tracking."""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np
from scipy import signal as sps

from aurora_web.inputs.music_analyzer_v2 import SourceDiscoveryV2
from aurora_web.tests.instrument_events import FAMILIES, SR


@dataclass(frozen=True)
class SourceEventLabelV2:
    source_id: int
    family: str
    family_index: int
    start_s: float
    end_s: float


@dataclass(frozen=True)
class SourceLabelFramesV2:
    active: np.ndarray
    onset: np.ndarray
    offset: np.ndarray
    family: np.ndarray
    source_id: np.ndarray
    frame_times: np.ndarray


@dataclass(frozen=True)
class SourceTrackingExampleV2:
    suite: str
    seed: int
    audio: np.ndarray
    labels: SourceLabelFramesV2
    events: tuple[SourceEventLabelV2, ...]
    sample_rate: int = SR


@dataclass(frozen=True)
class SourceTrackingDatasetConfigV2:
    duration_s: float = 30.0
    max_sources: int = 5
    hop: int = SourceDiscoveryV2.HOP
    sample_rate: int = SR
    noise_amp: float = 0.004


class SourceTrackingDatasetV2:
    """Deterministic synthetic source-label example builder."""

    FAMILY_NAMES = tuple(FAMILIES.keys()) + ("ping", "noise")
    FAMILY_TO_INDEX = {name: i for i, name in enumerate(FAMILY_NAMES)}
    HARD_PAIRS = (
        ("drum_lo", "bass"),
        ("drum_hi", "guitar"),
        ("blow", "voice"),
        ("cymbal", "noise"),
        ("drum_lo", "ping"),
    )
    SPLIT_OFFSETS = {"train": 0, "validation": 100_000, "test": 200_000}

    def __init__(self, config: SourceTrackingDatasetConfigV2 | None = None):
        self.config = config or SourceTrackingDatasetConfigV2()

    def suite_seeds(self, split: str, count: int) -> tuple[int, ...]:
        base = self.SPLIT_OFFSETS[split]
        return tuple(base + i for i in range(count))

    def build_single_30s_all_families(
        self,
        family: str,
        seed: int,
    ) -> SourceTrackingExampleV2:
        return self._render_sources(
            "single_30s_all_families",
            seed,
            [(0, family, self._event_times(seed, 1.0, self.config.duration_s))],
            self.config.duration_s,
        )

    def build_sequential_handoff(
        self,
        seed: int,
        n_sources: int | None = None,
    ) -> SourceTrackingExampleV2:
        rng = np.random.default_rng(seed)
        n = n_sources or int(rng.integers(3, 8))
        families = list(rng.choice(self.FAMILY_NAMES[:-1], size=n, replace=True))
        duration = 30.0 * n
        source_specs = []
        for source_id, family in enumerate(families):
            start = 30.0 * source_id
            times = self._event_times(seed + source_id, 1.0, start + 30.0,
                                      start_s=start + 1.0)
            source_specs.append((source_id, family, times))
        return self._render_sources("sequential_handoff", seed, source_specs, duration)

    def build_duo_interleaved_hard(
        self,
        pair: tuple[str, str],
        seed: int,
    ) -> SourceTrackingExampleV2:
        return self._build_interleaved("duo_interleaved_hard", pair, seed)

    def build_duo_unison_hard(
        self,
        pair: tuple[str, str],
        seed: int,
    ) -> SourceTrackingExampleV2:
        return self._build_unison("duo_unison_hard", pair, seed)

    def build_trio_interleaved(
        self,
        seed: int,
    ) -> SourceTrackingExampleV2:
        rng = np.random.default_rng(seed)
        pair = self.HARD_PAIRS[int(rng.integers(len(self.HARD_PAIRS)))]
        distractors = [f for f in self.FAMILY_NAMES[:-1] if f not in pair]
        trio = pair + (distractors[int(rng.integers(len(distractors)))],)
        return self._build_interleaved("trio_interleaved", trio, seed)

    def build_trio_unison(self, seed: int) -> SourceTrackingExampleV2:
        rng = np.random.default_rng(seed)
        pair = self.HARD_PAIRS[int(rng.integers(len(self.HARD_PAIRS)))]
        distractors = [f for f in self.FAMILY_NAMES[:-1] if f not in pair]
        trio = pair + (distractors[int(rng.integers(len(distractors)))],)
        return self._build_unison("trio_unison", trio, seed)

    def build_noise_silence_decay(self, seed: int) -> SourceTrackingExampleV2:
        # One labeled cymbal long tail, one labeled noise floor, and silence gaps.
        duration = self.config.duration_s
        cymbal_times = (2.0, 12.0, 22.0)
        noise_times = tuple(np.arange(0.0, duration, 3.0))
        return self._render_sources(
            "noise_silence_decay",
            seed,
            [(0, "cymbal", cymbal_times), (1, "noise", noise_times)],
            duration,
        )

    def _build_interleaved(
        self,
        suite: str,
        families: tuple[str, ...],
        seed: int,
    ) -> SourceTrackingExampleV2:
        rng = np.random.default_rng(seed)
        duration = self.config.duration_s
        offsets = np.linspace(0.0, 0.75, len(families), endpoint=False)
        source_specs = []
        for source_id, family in enumerate(families):
            period = float(rng.uniform(0.75, 1.35))
            times = self._event_times(
                seed + 37 * source_id,
                period,
                duration,
                start_s=1.0 + float(offsets[source_id]),
            )
            source_specs.append((source_id, family, times))
        return self._render_sources(suite, seed, source_specs, duration)

    def _build_unison(
        self,
        suite: str,
        families: tuple[str, ...],
        seed: int,
    ) -> SourceTrackingExampleV2:
        duration = self.config.duration_s
        times = self._event_times(seed, 1.0, duration, start_s=1.0)
        source_specs = [(source_id, family, times)
                        for source_id, family in enumerate(families)]
        return self._render_sources(suite, seed, source_specs, duration)

    def _event_times(
        self,
        seed: int,
        period_s: float,
        duration_s: float,
        start_s: float = 1.0,
    ) -> tuple[float, ...]:
        rng = np.random.default_rng(seed)
        times = []
        t = start_s
        while t < duration_s - 1.0:
            times.append(float(t + rng.uniform(-0.015, 0.015)))
            t += period_s
        return tuple(times)

    def _render_sources(
        self,
        suite: str,
        seed: int,
        source_specs: list[tuple[int, str, tuple[float, ...]]],
        duration_s: float,
    ) -> SourceTrackingExampleV2:
        rng = np.random.default_rng(seed)
        n = int(duration_s * self.config.sample_rate)
        audio = np.zeros(n, dtype=np.float32)
        events: list[SourceEventLabelV2] = []

        for source_id, family, times in source_specs:
            source_rng = np.random.default_rng(seed + 997 * (source_id + 1))
            for t in times:
                event = self._make_event(source_rng, family)
                start = int(max(0, round(t * self.config.sample_rate)))
                end = min(n, start + len(event))
                if end <= start:
                    continue
                audio[start:end] += event[:end - start]
                events.append(SourceEventLabelV2(
                    source_id=source_id,
                    family=family,
                    family_index=self.FAMILY_TO_INDEX[family],
                    start_s=start / self.config.sample_rate,
                    end_s=end / self.config.sample_rate,
                ))

        audio += rng.standard_normal(n).astype(np.float32) * self.config.noise_amp
        peak = float(np.max(np.abs(audio)))
        if peak > 1e-9:
            audio = (audio / peak * 0.8).astype(np.float32)
        labels = self._labels_from_events(events, n)
        return SourceTrackingExampleV2(
            suite=suite,
            seed=seed,
            audio=audio,
            labels=labels,
            events=tuple(events),
            sample_rate=self.config.sample_rate,
        )

    def _make_event(self, rng: np.random.Generator, family: str) -> np.ndarray:
        if family in FAMILIES:
            gen = FAMILIES[family][int(rng.integers(len(FAMILIES[family])))]
            return gen(rng).astype(np.float32)
        if family == "ping":
            return self._ping(rng)
        if family == "noise":
            return self._noise(rng)
        raise KeyError(f"unknown family {family!r}")

    def _ping(self, rng: np.random.Generator) -> np.ndarray:
        length = int(0.16 * self.config.sample_rate)
        t = np.arange(length) / self.config.sample_rate
        freq = float(rng.uniform(3500.0, 5200.0))
        env = np.exp(-t * 35.0)
        sig = np.sin(2 * np.pi * freq * t) * env
        return (sig * rng.uniform(0.45, 0.7)).astype(np.float32)

    def _noise(self, rng: np.random.Generator) -> np.ndarray:
        length = int(1.4 * self.config.sample_rate)
        raw = rng.standard_normal(length).astype(np.float32)
        sos = sps.butter(2, [1200 / (self.config.sample_rate / 2),
                             9000 / (self.config.sample_rate / 2)],
                         "bandpass", output="sos")
        noise = sps.sosfilt(sos, raw).astype(np.float32)
        env = np.linspace(0.5, 0.3, length, dtype=np.float32)
        return noise * env * 0.12

    def _labels_from_events(
        self,
        events: list[SourceEventLabelV2],
        n_samples: int,
    ) -> SourceLabelFramesV2:
        n_frames = int(np.ceil(n_samples / self.config.hop))
        shape = (n_frames, self.config.max_sources)
        active = np.zeros(shape, dtype=np.float32)
        onset = np.zeros(shape, dtype=np.float32)
        offset = np.zeros(shape, dtype=np.float32)
        family = np.full(shape, -1, dtype=np.int32)
        source_id = np.full(shape, -1, dtype=np.int32)
        frame_times = np.arange(n_frames, dtype=np.float32) * (
            self.config.hop / self.config.sample_rate)

        for event in events:
            if event.source_id >= self.config.max_sources:
                continue
            start = max(0, int(np.floor(event.start_s * self.config.sample_rate
                                        / self.config.hop)))
            end = min(n_frames, int(np.ceil(event.end_s * self.config.sample_rate
                                            / self.config.hop)))
            if end <= start:
                continue
            slot = event.source_id
            active[start:end, slot] = 1.0
            family[start:end, slot] = event.family_index
            source_id[start:end, slot] = event.source_id
            onset[start, slot] = 1.0
            offset[end - 1, slot] = 1.0

        return SourceLabelFramesV2(
            active=active,
            onset=onset,
            offset=offset,
            family=family,
            source_id=source_id,
            frame_times=frame_times,
        )
