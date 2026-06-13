"""Attention-only source-label tracking shell for ADR 0007.

V2 is intentionally separate from ``music_analyzer.py``.  It owns a small
40-band streaming frontend and delegates all source-label prediction to a
model boundary.  It does not run NMF, beat tracking, metrical gates, or
display-row scoring.
"""

from __future__ import annotations

import time
from dataclasses import dataclass
from typing import Protocol

import numpy as np


@dataclass(frozen=True)
class NeuralInputV2:
    """Model input for one streaming label-prediction step."""

    frames: np.ndarray                    # (T, 40), last context window
    previous_activity: np.ndarray         # (N,)
    previous_family_logits: np.ndarray    # (N, FAM)
    previous_identity: np.ndarray         # (N, D)
    previous_confidence: np.ndarray       # (N,)
    volume: float
    timestamp: float


@dataclass
class SourcePredictionV2:
    """Fixed-slot label prediction for active sources."""

    activity: np.ndarray                  # (N,), probability in [0, 1]
    family_logits: np.ndarray             # (N, FAM)
    identity: np.ndarray                  # (N, D), stable source embedding
    onset: np.ndarray                     # (N,), probability in [0, 1]
    offset: np.ndarray                    # (N,), probability in [0, 1]
    confidence: np.ndarray                # (N,), probability in [0, 1]

    @classmethod
    def empty(
        cls,
        max_sources: int,
        n_families: int,
        identity_dim: int,
    ) -> "SourcePredictionV2":
        return cls(
            activity=np.zeros(max_sources, dtype=np.float32),
            family_logits=np.zeros((max_sources, n_families), dtype=np.float32),
            identity=np.zeros((max_sources, identity_dim), dtype=np.float32),
            onset=np.zeros(max_sources, dtype=np.float32),
            offset=np.zeros(max_sources, dtype=np.float32),
            confidence=np.zeros(max_sources, dtype=np.float32),
        )


class NeuralSourceLabelModelV2(Protocol):
    """Inference boundary for trained source-label trackers."""

    def predict(self, model_input: NeuralInputV2) -> SourcePredictionV2:
        """Predict source labels from the rolling context."""


@dataclass
class MusicFeaturesV2:
    """Feature snapshot emitted by ``MusicAnalyzerV2``.

    These fields are label-prediction outputs, not display-row assignments.
    """

    timestamp: float = 0.0
    volume: float = 0.0
    bands: np.ndarray | None = None
    source_activity: np.ndarray | None = None
    source_family_logits: np.ndarray | None = None
    source_identity: np.ndarray | None = None
    source_onset: np.ndarray | None = None
    source_offset: np.ndarray | None = None
    source_confidence: np.ndarray | None = None

    @property
    def spectrum(self) -> np.ndarray | None:
        return self.bands


class SourceDiscoveryV2:
    """Rolling log-band context plus model-owned source-label inference."""

    HOP = 256
    WIN = 2048
    F = 40
    LOG_MIN_HZ = 40.0
    LOG_MAX_HZ = 16000.0
    DEFAULT_CONTEXT_SECONDS = 30.0
    PEAK_DECAY = 0.9996

    def __init__(
        self,
        sample_rate: int = 44100,
        max_sources: int = 5,
        n_families: int = 7,
        identity_dim: int = 32,
        model: NeuralSourceLabelModelV2 | None = None,
        context_seconds: float = DEFAULT_CONTEXT_SECONDS,
    ):
        self.sample_rate = sample_rate
        self.max_sources = max_sources
        self.n_families = n_families
        self.identity_dim = identity_dim
        self.model = model
        self.hop_dt = self.HOP / sample_rate
        self.context_hops = max(1, int(round(context_seconds / self.hop_dt)))

        self._ring = np.zeros(self.WIN, dtype=np.float32)
        self._pending = np.zeros(0, dtype=np.float32)
        self._window = np.hanning(self.WIN).astype(np.float32)
        self._fold = self._build_log_fold()
        self._peak = np.full(self.F, 1e-6, dtype=np.float32)
        self._context = np.zeros((self.context_hops, self.F), dtype=np.float32)
        self._last_frame = np.zeros(self.F, dtype=np.float32)
        self._last_prediction = SourcePredictionV2.empty(
            max_sources, n_families, identity_dim)

    @property
    def context_frames(self) -> np.ndarray:
        """Copy of the rolling model context, shaped ``(T, 40)``."""
        return self._context.copy()

    @property
    def last_prediction(self) -> SourcePredictionV2:
        """Last normalized model prediction."""
        return self._last_prediction

    def _build_log_fold(self) -> np.ndarray:
        freqs = np.fft.rfftfreq(self.WIN, 1.0 / self.sample_rate)
        edges = np.logspace(np.log10(self.LOG_MIN_HZ),
                            np.log10(self.LOG_MAX_HZ), self.F + 1)
        fold = np.zeros((self.F, len(freqs)), dtype=np.float32)
        for i in range(self.F):
            lo, hi = edges[i], edges[i + 1]
            idx = np.where((freqs >= lo) & (freqs < hi))[0]
            if len(idx) == 0:
                idx = np.array([min(np.searchsorted(freqs, lo), len(freqs) - 1)])
            fold[i, idx] = 1.0 / len(idx)
        return fold

    def _append_hop(self, hop: np.ndarray) -> np.ndarray:
        self._ring = np.roll(self._ring, -self.HOP)
        self._ring[-self.HOP:] = hop
        mag = np.abs(np.fft.rfft(self._ring * self._window))
        bands = self._fold @ mag
        self._peak = np.maximum(bands, self._peak * self.PEAK_DECAY)
        frame = np.clip(bands / np.maximum(self._peak, 1e-6), 0.0, 1.0)
        self._context = np.roll(self._context, -1, axis=0)
        self._context[-1] = frame.astype(np.float32)
        self._last_frame = self._context[-1].copy()
        return self._last_frame

    def _model_input(self, volume: float, timestamp: float) -> NeuralInputV2:
        prev = self._last_prediction
        return NeuralInputV2(
            frames=self.context_frames,
            previous_activity=prev.activity.copy(),
            previous_family_logits=prev.family_logits.copy(),
            previous_identity=prev.identity.copy(),
            previous_confidence=prev.confidence.copy(),
            volume=volume,
            timestamp=timestamp,
        )

    def _normalize_prediction(self, prediction: SourcePredictionV2) -> SourcePredictionV2:
        n = self.max_sources
        fam = self.n_families
        ident = self.identity_dim

        activity = np.zeros(n, dtype=np.float32)
        family_logits = np.zeros((n, fam), dtype=np.float32)
        identity = np.zeros((n, ident), dtype=np.float32)
        onset = np.zeros(n, dtype=np.float32)
        offset = np.zeros(n, dtype=np.float32)
        confidence = np.zeros(n, dtype=np.float32)

        pn = min(n, len(prediction.activity))
        pf = min(fam, prediction.family_logits.shape[1])
        pi = min(ident, prediction.identity.shape[1])
        activity[:pn] = np.clip(prediction.activity[:pn], 0.0, 1.0)
        family_logits[:pn, :pf] = prediction.family_logits[:pn, :pf]
        identity[:pn, :pi] = prediction.identity[:pn, :pi]
        onset[:pn] = np.clip(prediction.onset[:pn], 0.0, 1.0)
        offset[:pn] = np.clip(prediction.offset[:pn], 0.0, 1.0)
        confidence[:pn] = np.clip(prediction.confidence[:pn], 0.0, 1.0)
        return SourcePredictionV2(
            activity=activity,
            family_logits=family_logits,
            identity=identity,
            onset=onset,
            offset=offset,
            confidence=confidence,
        )

    def _predict(self, volume: float, timestamp: float) -> SourcePredictionV2:
        if self.model is None:
            return SourcePredictionV2.empty(
                self.max_sources, self.n_families, self.identity_dim)
        return self._normalize_prediction(
            self.model.predict(self._model_input(volume, timestamp)))

    def process_chunk(
        self,
        chunk: np.ndarray,
        timestamp: float,
        volume: float,
    ) -> tuple[np.ndarray, SourcePredictionV2]:
        samples = np.concatenate([self._pending, chunk.astype(np.float32)])
        n_hops = len(samples) // self.HOP
        self._pending = samples[n_hops * self.HOP:]
        for i in range(n_hops):
            hop = samples[i * self.HOP:(i + 1) * self.HOP]
            self._append_hop(hop)
        self._last_prediction = self._predict(volume, timestamp)
        return self._last_frame.copy(), self._last_prediction


class MusicAnalyzerV2:
    """Attention-model label tracker entry point."""

    def __init__(
        self,
        sample_rate: int = 44100,
        hop_size: int = 1024,
        max_sources: int = 5,
        n_families: int = 7,
        identity_dim: int = 32,
        model: NeuralSourceLabelModelV2 | None = None,
        clock=time.time,
    ):
        self.sample_rate = sample_rate
        self.hop_size = hop_size
        self._clock = clock
        self.discovery = SourceDiscoveryV2(
            sample_rate=sample_rate,
            max_sources=max_sources,
            n_families=n_families,
            identity_dim=identity_dim,
            model=model,
        )
        self.features = MusicFeaturesV2()

    def process(self, chunk: np.ndarray) -> MusicFeaturesV2:
        now = self._clock()
        chunk32 = chunk.astype(np.float32)
        volume = float(np.sqrt(np.mean(chunk32 ** 2)))
        bands, prediction = self.discovery.process_chunk(chunk32, now, volume)
        self.features = MusicFeaturesV2(
            timestamp=now,
            volume=volume,
            bands=bands,
            source_activity=prediction.activity,
            source_family_logits=prediction.family_logits,
            source_identity=prediction.identity,
            source_onset=prediction.onset,
            source_offset=prediction.offset,
            source_confidence=prediction.confidence,
        )
        return self.features
