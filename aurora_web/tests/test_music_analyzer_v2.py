"""Tests for the ADR 0007 V2 label-tracking shell."""

import numpy as np

from aurora_web.inputs.music_analyzer_v2 import (
    MusicAnalyzerV2,
    SourceDiscoveryV2,
    SourcePredictionV2,
)

SR = 44100
HOP = 1024


class FakeClock:
    def __init__(self):
        self.t = 1000.0

    def __call__(self):
        return self.t

    def advance(self, dt):
        self.t += dt


class ConstantLabelModel:
    def __init__(self):
        self.inputs = []

    def predict(self, model_input):
        self.inputs.append(model_input)
        family_logits = np.zeros((3, 9), dtype=np.float32)
        family_logits[0, 2] = 5.0
        identity = np.zeros((3, 8), dtype=np.float32)
        identity[0, 0] = 1.0
        return SourcePredictionV2(
            activity=np.array([0.8, 0.0, 0.0], dtype=np.float32),
            family_logits=family_logits,
            identity=identity,
            onset=np.array([0.7, 0.0, 0.0], dtype=np.float32),
            offset=np.array([0.0, 0.0, 0.0], dtype=np.float32),
            confidence=np.array([0.9, 0.0, 0.0], dtype=np.float32),
        )


class TestSourceDiscoveryV2:
    def test_keeps_rolling_log_band_context(self):
        sd = SourceDiscoveryV2(sample_rate=SR, max_sources=3,
                               n_families=9, identity_dim=8,
                               context_seconds=0.1)
        chunk = np.sin(2 * np.pi * 220 * np.arange(HOP) / SR).astype(np.float32)
        bands, prediction = sd.process_chunk(chunk, timestamp=1.0, volume=0.1)

        assert bands.shape == (SourceDiscoveryV2.F,)
        assert sd.context_frames.shape == (sd.context_hops, SourceDiscoveryV2.F)
        assert np.max(sd.context_frames[-4:]) > 0.0
        assert prediction.activity.shape == (3,)
        assert prediction.family_logits.shape == (3, 9)
        assert np.all(prediction.activity == 0.0)


class TestMusicAnalyzerV2:
    def test_process_delegates_label_slots_to_model(self):
        model = ConstantLabelModel()
        clock = FakeClock()
        analyzer = MusicAnalyzerV2(SR, HOP, max_sources=3, n_families=9,
                                   identity_dim=8, model=model, clock=clock)
        chunk = np.sin(2 * np.pi * 330 * np.arange(HOP) / SR).astype(np.float32)

        clock.advance(HOP / SR)
        features = analyzer.process(chunk)

        assert len(model.inputs) == 1
        assert model.inputs[0].frames.shape[1] == SourceDiscoveryV2.F
        assert np.allclose(features.source_activity, [0.8, 0.0, 0.0])
        assert features.source_family_logits.shape == (3, 9)
        assert np.argmax(features.source_family_logits[0]) == 2
        assert np.allclose(features.source_identity[0], [1.0, 0.0, 0.0, 0.0,
                                                         0.0, 0.0, 0.0, 0.0])
        assert np.allclose(features.source_onset, [0.7, 0.0, 0.0])
        assert np.allclose(features.source_confidence, [0.9, 0.0, 0.0])
        assert not hasattr(features, "source_centroid")

    def test_previous_prediction_is_autoregressive_input(self):
        model = ConstantLabelModel()
        clock = FakeClock()
        analyzer = MusicAnalyzerV2(SR, HOP, max_sources=3, n_families=9,
                                   identity_dim=8, model=model, clock=clock)
        chunk = np.ones(HOP, dtype=np.float32) * 0.1

        clock.advance(HOP / SR)
        analyzer.process(chunk)
        clock.advance(HOP / SR)
        analyzer.process(chunk)

        assert len(model.inputs) == 2
        assert model.inputs[0].previous_activity.tolist() == [0.0, 0.0, 0.0]
        assert np.allclose(model.inputs[1].previous_activity, [0.8, 0.0, 0.0])
        assert np.argmax(model.inputs[1].previous_family_logits[0]) == 2
