"""Attention-only source-label models for ADR 0007.

PyTorch is optional in this repository.  Importing this module is safe without
Torch; constructing the model classes requires Torch to be installed.
"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np
from scipy.optimize import linear_sum_assignment

try:  # pragma: no cover - exercised only when torch is installed
    import torch
    from torch import nn
    import torch.nn.functional as F
    HAVE_TORCH = True
except Exception:  # pragma: no cover - import guard
    torch = None
    nn = None
    F = None
    HAVE_TORCH = False


@dataclass(frozen=True)
class SourceTrackingModelConfigV2:
    input_bands: int = 40
    max_sources: int = 5
    n_families: int = 9
    identity_dim: int = 32
    model_dim: int = 128
    heads: int = 4
    dropout: float = 0.0


@dataclass(frozen=True)
class DualPathTransformerConfigV2(SourceTrackingModelConfigV2):
    chunk_size: int = 128
    chunk_hop: int = 64
    intra_layers: int = 4
    inter_layers: int = 4


@dataclass(frozen=True)
class PerceiverIOConfigV2(SourceTrackingModelConfigV2):
    n_latents: int = 128
    latent_layers: int = 6


@dataclass(frozen=True)
class SlotAttentionTransformerConfigV2(SourceTrackingModelConfigV2):
    encoder_layers: int = 4
    slot_iterations: int = 3


class _TorchRequired:
    def __init__(self, *args, **kwargs):
        raise ImportError("PyTorch is required for ADR 0007 attention models")


if HAVE_TORCH:

    class SourceTrackingHeadV2(nn.Module):
        """Decode source-slot tokens into label-prediction heads."""

        def __init__(self, config: SourceTrackingModelConfigV2):
            super().__init__()
            d = config.model_dim
            self.activity = nn.Linear(d, 1)
            self.family = nn.Linear(d, config.n_families)
            self.identity = nn.Linear(d, config.identity_dim)
            self.source_id = nn.Linear(d, config.max_sources)
            self.onset = nn.Linear(d, 1)
            self.offset = nn.Linear(d, 1)
            self.confidence = nn.Linear(d, 1)

        def forward(self, slots):
            return {
                "activity_logits": self.activity(slots).squeeze(-1),
                "family_logits": self.family(slots),
                "identity": self.identity(slots),
                "source_id_logits": self.source_id(slots),
                "onset_logits": self.onset(slots).squeeze(-1),
                "offset_logits": self.offset(slots).squeeze(-1),
                "confidence_logits": self.confidence(slots).squeeze(-1),
            }


    class DualPathTransformerSourceTrackerV2(nn.Module):
        """Dual-path transformer over local chunks and long-range summaries."""

        def __init__(self, config: DualPathTransformerConfigV2 | None = None):
            super().__init__()
            self.config = config or DualPathTransformerConfigV2()
            c = self.config
            self.input_proj = nn.Linear(c.input_bands, c.model_dim)
            self.prev_proj = nn.Linear(
                1 + c.n_families + c.identity_dim + 1, c.model_dim)
            enc_layer = lambda: nn.TransformerEncoderLayer(
                d_model=c.model_dim,
                nhead=c.heads,
                dim_feedforward=4 * c.model_dim,
                dropout=c.dropout,
                batch_first=True,
                norm_first=True,
            )
            self.intra = nn.TransformerEncoder(enc_layer(), num_layers=c.intra_layers)
            self.inter = nn.TransformerEncoder(enc_layer(), num_layers=c.inter_layers)
            self.slot_queries = nn.Parameter(torch.randn(c.max_sources, c.model_dim) * 0.02)
            self.slot_attn = nn.MultiheadAttention(
                c.model_dim, c.heads, dropout=c.dropout, batch_first=True)
            self.head = SourceTrackingHeadV2(c)

        def forward(
            self,
            frames,
            previous_activity=None,
            previous_family_logits=None,
            previous_identity=None,
            previous_confidence=None,
        ):
            c = self.config
            x = self.input_proj(frames)
            chunks = self._chunk_sequence(x)
            b, n_chunks, chunk_size, dim = chunks.shape
            local = self.intra(chunks.reshape(b * n_chunks, chunk_size, dim))
            local = local.reshape(b, n_chunks, chunk_size, dim)
            summaries = local.mean(dim=2)
            global_context = self.inter(summaries)
            queries = self._slot_queries(b)
            queries = queries + self._previous_tokens(
                b, frames.device, previous_activity, previous_family_logits,
                previous_identity, previous_confidence)
            slots, _ = self.slot_attn(queries, global_context, global_context)
            return self.head(slots)

        def _chunk_sequence(self, x):
            b, t, d = x.shape
            c = self.config
            if t < c.chunk_size:
                pad = c.chunk_size - t
            else:
                rem = (t - c.chunk_size) % c.chunk_hop
                pad = 0 if rem == 0 else c.chunk_hop - rem
            if pad:
                x = torch.cat([x, x.new_zeros(b, pad, d)], dim=1)
            chunks = x.unfold(dimension=1, size=c.chunk_size, step=c.chunk_hop)
            return chunks.transpose(-1, -2).contiguous()

        def _slot_queries(self, batch_size):
            return self.slot_queries.unsqueeze(0).expand(batch_size, -1, -1)

        def _previous_tokens(
            self,
            batch_size,
            device,
            previous_activity,
            previous_family_logits,
            previous_identity,
            previous_confidence,
        ):
            c = self.config
            if previous_activity is None:
                return torch.zeros(batch_size, c.max_sources, c.model_dim, device=device)
            if previous_family_logits is None:
                previous_family_logits = torch.zeros(
                    batch_size, c.max_sources, c.n_families, device=device)
            if previous_identity is None:
                previous_identity = torch.zeros(
                    batch_size, c.max_sources, c.identity_dim, device=device)
            if previous_confidence is None:
                previous_confidence = torch.zeros(
                    batch_size, c.max_sources, device=device)
            prev = torch.cat([
                previous_activity.unsqueeze(-1),
                previous_family_logits,
                previous_identity,
                previous_confidence.unsqueeze(-1),
            ], dim=-1)
            return self.prev_proj(prev)


    class PerceiverIOSourceTrackerV2(nn.Module):
        """Perceiver IO source tracker with latent bottleneck attention."""

        def __init__(self, config: PerceiverIOConfigV2 | None = None):
            super().__init__()
            self.config = config or PerceiverIOConfigV2()
            c = self.config
            self.input_proj = nn.Linear(c.input_bands, c.model_dim)
            self.latents = nn.Parameter(torch.randn(c.n_latents, c.model_dim) * 0.02)
            self.cross_in = nn.MultiheadAttention(
                c.model_dim, c.heads, dropout=c.dropout, batch_first=True)
            layer = nn.TransformerEncoderLayer(
                d_model=c.model_dim,
                nhead=c.heads,
                dim_feedforward=4 * c.model_dim,
                dropout=c.dropout,
                batch_first=True,
                norm_first=True,
            )
            self.latent_blocks = nn.TransformerEncoder(layer, num_layers=c.latent_layers)
            self.output_queries = nn.Parameter(
                torch.randn(c.max_sources, c.model_dim) * 0.02)
            self.cross_out = nn.MultiheadAttention(
                c.model_dim, c.heads, dropout=c.dropout, batch_first=True)
            self.head = SourceTrackingHeadV2(c)

        def forward(self, frames, **unused_previous):
            b = frames.shape[0]
            x = self.input_proj(frames)
            latents = self.latents.unsqueeze(0).expand(b, -1, -1)
            latents, _ = self.cross_in(latents, x, x)
            latents = self.latent_blocks(latents)
            queries = self.output_queries.unsqueeze(0).expand(b, -1, -1)
            slots, _ = self.cross_out(queries, latents, latents)
            return self.head(slots)


    class SlotAttentionV2(nn.Module):
        """Attention-only slot binding block without recurrent updates."""

        def __init__(self, config: SlotAttentionTransformerConfigV2):
            super().__init__()
            c = config
            self.config = c
            self.slots = nn.Parameter(torch.randn(c.max_sources, c.model_dim) * 0.02)
            self.norm_inputs = nn.LayerNorm(c.model_dim)
            self.norm_slots = nn.LayerNorm(c.model_dim)
            self.attn = nn.MultiheadAttention(
                c.model_dim, c.heads, dropout=c.dropout, batch_first=True)
            self.mlp = nn.Sequential(
                nn.LayerNorm(c.model_dim),
                nn.Linear(c.model_dim, 4 * c.model_dim),
                nn.GELU(),
                nn.Linear(4 * c.model_dim, c.model_dim),
            )

        def forward(self, inputs):
            b = inputs.shape[0]
            slots = self.slots.unsqueeze(0).expand(b, -1, -1)
            inputs = self.norm_inputs(inputs)
            for _ in range(self.config.slot_iterations):
                update, _ = self.attn(self.norm_slots(slots), inputs, inputs)
                slots = slots + update
                slots = slots + self.mlp(slots)
            return slots


    class SlotAttentionTransformerSourceTrackerV2(nn.Module):
        """Transformer frame encoder followed by competitive slot attention."""

        def __init__(self, config: SlotAttentionTransformerConfigV2 | None = None):
            super().__init__()
            self.config = config or SlotAttentionTransformerConfigV2()
            c = self.config
            self.input_proj = nn.Linear(c.input_bands, c.model_dim)
            layer = nn.TransformerEncoderLayer(
                d_model=c.model_dim,
                nhead=c.heads,
                dim_feedforward=4 * c.model_dim,
                dropout=c.dropout,
                batch_first=True,
                norm_first=True,
            )
            self.encoder = nn.TransformerEncoder(layer, num_layers=c.encoder_layers)
            self.slot_attention = SlotAttentionV2(c)
            self.head = SourceTrackingHeadV2(c)

        def forward(self, frames, **unused_previous):
            encoded = self.encoder(self.input_proj(frames))
            return self.head(self.slot_attention(encoded))


    class SourceTrackingHungarianLossV2(nn.Module):
        """Permutation-invariant label loss for source slots."""

        def __init__(
            self,
            activity_weight: float = 1.0,
            family_weight: float = 1.0,
            onset_weight: float = 0.5,
            offset_weight: float = 0.5,
            identity_weight: float = 0.02,
            source_id_weight: float = 0.5,
            temporal_identity_weight: float = 0.25,
            contrastive_identity_weight: float = 0.25,
            activity_pos_weight: float = 1.0,
            onset_pos_weight: float = 1.0,
            offset_pos_weight: float = 1.0,
            family_class_weight=None,
            contrastive_margin: float = 0.5,
        ):
            super().__init__()
            self.activity_weight = activity_weight
            self.family_weight = family_weight
            self.onset_weight = onset_weight
            self.offset_weight = offset_weight
            self.identity_weight = identity_weight
            self.source_id_weight = source_id_weight
            self.temporal_identity_weight = temporal_identity_weight
            self.contrastive_identity_weight = contrastive_identity_weight
            self.activity_pos_weight = activity_pos_weight
            self.onset_pos_weight = onset_pos_weight
            self.offset_pos_weight = offset_pos_weight
            self.contrastive_margin = contrastive_margin
            if family_class_weight is None:
                self.register_buffer("family_class_weight", None)
            else:
                self.register_buffer(
                    "family_class_weight",
                    torch.as_tensor(family_class_weight, dtype=torch.float32),
                )

        def forward(self, output, target):
            activity = target["activity"].float()
            family = target["family"].long()
            source_id = target.get("source_id")
            onset = target["onset"].float()
            offset = target["offset"].float()
            identity_target = target.get("identity")

            assignments = self._assign(output, activity, family)
            aligned = self._align_output(output, assignments)

            losses = {}
            losses["activity"] = F.binary_cross_entropy_with_logits(
                aligned["activity_logits"], activity,
                pos_weight=self._pos_weight(activity, self.activity_pos_weight))
            active = activity > 0.5
            if active.any():
                losses["family"] = F.cross_entropy(
                    aligned["family_logits"][active], family[active],
                    weight=self.family_class_weight)
            else:
                losses["family"] = aligned["family_logits"].sum() * 0.0
            if source_id is not None and active.any():
                losses["source_id"] = F.cross_entropy(
                    aligned["source_id_logits"][active],
                    source_id.long()[active],
                )
            else:
                losses["source_id"] = aligned["source_id_logits"].sum() * 0.0
            losses["onset"] = F.binary_cross_entropy_with_logits(
                aligned["onset_logits"], onset,
                pos_weight=self._pos_weight(onset, self.onset_pos_weight))
            losses["offset"] = F.binary_cross_entropy_with_logits(
                aligned["offset_logits"], offset,
                pos_weight=self._pos_weight(offset, self.offset_pos_weight))
            if identity_target is not None and active.any():
                losses["identity"] = F.mse_loss(
                    F.normalize(aligned["identity"][active], dim=-1),
                    F.normalize(identity_target.float()[active], dim=-1),
                )
            else:
                losses["identity"] = aligned["identity"].sum() * 0.0

            total = (self.activity_weight * losses["activity"]
                     + self.family_weight * losses["family"]
                     + self.source_id_weight * losses["source_id"]
                     + self.onset_weight * losses["onset"]
                     + self.offset_weight * losses["offset"]
                     + self.identity_weight * losses["identity"])
            losses["total"] = total
            return losses

        def sequence_losses(self, output, target, sequence_shape):
            """Losses over adjacent frames after slot/source alignment."""
            batch_size, sequence_length = sequence_shape
            base = self.forward(output, target)
            assignments = self._assign(
                output,
                target["activity"].float(),
                target["family"].long(),
            )
            aligned = self._align_output(output, assignments)
            identity = F.normalize(aligned["identity"], dim=-1).reshape(
                batch_size, sequence_length,
                target["activity"].shape[1], -1)
            activity = target["activity"].float().reshape(
                batch_size, sequence_length, target["activity"].shape[1])
            source_id = target["source_id"].long().reshape(
                batch_size, sequence_length, target["activity"].shape[1])
            temporal = self._temporal_identity_loss(identity, activity, source_id)
            contrastive = self._contrastive_identity_loss(identity, activity, source_id)
            base["temporal_identity"] = temporal
            base["contrastive_identity"] = contrastive
            base["total"] = (
                base["total"]
                + self.temporal_identity_weight * temporal
                + self.contrastive_identity_weight * contrastive
            )
            return base

        def _pos_weight(self, target, value):
            return torch.full((target.shape[-1],), float(value), device=target.device)

        def _temporal_identity_loss(self, identity, activity, source_id):
            losses = []
            for t in range(identity.shape[1] - 1):
                active = torch.logical_and(activity[:, t] > 0.5, activity[:, t + 1] > 0.5)
                same_id = source_id[:, t] == source_id[:, t + 1]
                mask = torch.logical_and(active, same_id)
                if mask.any():
                    losses.append(F.mse_loss(identity[:, t][mask], identity[:, t + 1][mask]))
            if not losses:
                return identity.sum() * 0.0
            return torch.stack(losses).mean()

        def _contrastive_identity_loss(self, identity, activity, source_id):
            pull_terms = []
            push_terms = []
            for b in range(identity.shape[0]):
                active = activity[b] > 0.5
                if not active.any():
                    continue
                vectors = identity[b][active]
                ids = source_id[b][active]
                if len(vectors) < 2:
                    continue
                sim = vectors @ vectors.T
                same = ids[:, None] == ids[None, :]
                eye = torch.eye(len(vectors), dtype=torch.bool, device=vectors.device)
                same = torch.logical_and(same, ~eye)
                different = torch.logical_and(~same, ~eye)
                if same.any():
                    pull_terms.append((1.0 - sim[same]).mean())
                if different.any():
                    push_terms.append(F.relu(sim[different] - self.contrastive_margin).mean())
            terms = pull_terms + push_terms
            if not terms:
                return identity.sum() * 0.0
            return torch.stack(terms).mean()

        def _assign(self, output, activity, family):
            probs = torch.sigmoid(output["activity_logits"]).detach().cpu().numpy()
            fam_pred = output["family_logits"].detach().softmax(dim=-1).cpu().numpy()
            act = activity.detach().cpu().numpy()
            fam = family.detach().cpu().numpy()
            assignments = []
            for b in range(act.shape[0]):
                cost = np.zeros((act.shape[1], probs.shape[1]), dtype=np.float32)
                for true_slot in range(act.shape[1]):
                    for pred_slot in range(probs.shape[1]):
                        active_cost = abs(act[b, true_slot] - probs[b, pred_slot])
                        if act[b, true_slot] > 0.5 and fam[b, true_slot] >= 0:
                            fam_cost = 1.0 - fam_pred[b, pred_slot, fam[b, true_slot]]
                        else:
                            fam_cost = 0.0
                        cost[true_slot, pred_slot] = active_cost + fam_cost
                rows, cols = linear_sum_assignment(cost)
                order = np.zeros(act.shape[1], dtype=np.int64)
                for row, col in zip(rows, cols):
                    order[row] = col
                assignments.append(order)
            return torch.as_tensor(np.stack(assignments), device=activity.device)

        def _align_output(self, output, assignments):
            batch = torch.arange(assignments.shape[0], device=assignments.device)[:, None]
            aligned = {}
            for key, value in output.items():
                if value.ndim == 2:
                    aligned[key] = value[batch, assignments]
                else:
                    aligned[key] = value[batch, assignments, :]
            return aligned

else:
    SourceTrackingHeadV2 = _TorchRequired
    DualPathTransformerSourceTrackerV2 = _TorchRequired
    PerceiverIOSourceTrackerV2 = _TorchRequired
    SlotAttentionV2 = _TorchRequired
    SlotAttentionTransformerSourceTrackerV2 = _TorchRequired
    SourceTrackingHungarianLossV2 = _TorchRequired
