"""Forward-shape tests for optional ADR 0007 attention models."""

import pytest

torch = pytest.importorskip("torch")

from aurora_web.models.source_tracking_attention_v2 import (
    DualPathTransformerConfigV2,
    DualPathTransformerSourceTrackerV2,
    PerceiverIOConfigV2,
    PerceiverIOSourceTrackerV2,
    SlotAttentionTransformerConfigV2,
    SlotAttentionTransformerSourceTrackerV2,
)


class TestAttentionSourceTrackersV2:
    def test_dual_path_transformer_output_shapes(self):
        config = DualPathTransformerConfigV2(
            max_sources=3,
            n_families=9,
            identity_dim=8,
            model_dim=32,
            heads=4,
            chunk_size=16,
            chunk_hop=8,
            intra_layers=1,
            inter_layers=1,
        )
        model = DualPathTransformerSourceTrackerV2(config)
        frames = torch.randn(2, 40, config.input_bands)
        previous_activity = torch.zeros(2, config.max_sources)
        previous_family = torch.zeros(2, config.max_sources, config.n_families)
        previous_identity = torch.zeros(2, config.max_sources, config.identity_dim)
        previous_confidence = torch.zeros(2, config.max_sources)

        out = model(frames, previous_activity, previous_family,
                    previous_identity, previous_confidence)

        assert out["activity_logits"].shape == (2, 3)
        assert out["family_logits"].shape == (2, 3, 9)
        assert out["identity"].shape == (2, 3, 8)
        assert out["source_id_logits"].shape == (2, 3, 3)
        assert out["onset_logits"].shape == (2, 3)
        assert out["offset_logits"].shape == (2, 3)
        assert out["confidence_logits"].shape == (2, 3)

    def test_perceiver_io_output_shapes(self):
        config = PerceiverIOConfigV2(
            max_sources=3,
            n_families=9,
            identity_dim=8,
            model_dim=32,
            heads=4,
            n_latents=8,
            latent_layers=1,
        )
        model = PerceiverIOSourceTrackerV2(config)

        out = model(torch.randn(2, 40, config.input_bands))

        assert out["activity_logits"].shape == (2, 3)
        assert out["family_logits"].shape == (2, 3, 9)
        assert out["identity"].shape == (2, 3, 8)
        assert out["source_id_logits"].shape == (2, 3, 3)

    def test_slot_attention_transformer_output_shapes(self):
        config = SlotAttentionTransformerConfigV2(
            max_sources=3,
            n_families=9,
            identity_dim=8,
            model_dim=32,
            heads=4,
            encoder_layers=1,
            slot_iterations=2,
        )
        model = SlotAttentionTransformerSourceTrackerV2(config)

        out = model(torch.randn(2, 24, config.input_bands))

        assert out["activity_logits"].shape == (2, 3)
        assert out["family_logits"].shape == (2, 3, 9)
        assert out["identity"].shape == (2, 3, 8)
        assert out["source_id_logits"].shape == (2, 3, 3)
