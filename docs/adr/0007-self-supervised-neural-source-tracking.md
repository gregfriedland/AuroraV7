# ADR 0007: Attention-Only Neural Source Tracking

**Status:** Proposed
**Date:** 2026-06-12

## Context

ADR 0006 improved the hand-built source tracker, but its validation still
passes through the visual display: source clusters become rows, rows are lit,
and the tests infer correctness from rendered pixels. That hides the actual
machine-learning problem. V2 should predict labels directly: which synthetic
sources are active, which instrument family each source belongs to, and
whether source identity is stable through time.

V2 is a parallel path. It must not depend on the current NMF clustering,
beat tracker, metrical gates, or display-row scoring.

## Decision

Build `MusicAnalyzerV2` / `SourceDiscoveryV2` as a neutral model boundary for
attention-only source-label prediction:

- input: the last 30 seconds of 40 log-spaced audio frames at the existing
  256-sample hop, plus previous source predictions;
- output: a fixed set of source slots with activity probability, family
  logits, identity embeddings, onset/offset probabilities, and confidence;
- validation: label-only metrics against synthetic ground truth;
- excluded: `SignalGridDrawer`, row coverage, false lighting, multi-row
  display rate, TCN baselines, Conv-TasNet baselines, and RNN baselines.

## Synthetic Data

The generator creates audio and exact frame-aligned source labels. Required
suites:

- `single_30s_all_families`: one instrument active for 30 s, with varied
  notes, speed, articulation, amplitude, gaps, and long decay.
- `sequential_handoff`: instrument A for 30 s, then B for 30 s, through
  three to seven instruments; tests identity creation and disappearance.
- `duo_interleaved_hard`: two instruments on separate rhythms, using hard
  pairs from ADR 0006.
- `duo_unison_hard`: two instruments starting together, so rhythm alone
  cannot separate them.
- `trio_interleaved`: hard pair plus distractor on separate rhythms.
- `trio_unison`: three overlapping instruments.
- `noise_silence_decay`: silence, noise, and long-tail stress cases.

Labels per frame:

- active source IDs;
- source-present mask;
- instrument-family index;
- onset and offset flags;
- optional analysis metadata such as pitch/register, never required for the
  model output.

## Attention-Only Architectures

### Dual-Path Transformer

Split the 30-second context into overlapping chunks. Apply self-attention
inside each chunk, summarize each chunk, then apply self-attention across
chunk summaries. Learned source-slot queries attend to the global summaries
and emit label predictions.

Default shape:

- chunk size: 128 frames;
- chunk hop: 64 frames;
- model dimension: 128;
- heads: 4;
- layers: 4 intra-chunk + 4 inter-chunk;
- source slots: 5.

This follows the long-sequence motivation of SepFormer and DPTNet-style
speech separation, but V2 predicts labels rather than waveform masks.

References:

- SepFormer: https://arxiv.org/abs/2010.13154
- DPTNet: https://arxiv.org/abs/2007.13975

### Perceiver IO

Use cross-attention from the full frame sequence into a fixed latent array,
process the latents with self-attention, then use output source-slot queries
to decode predictions.

Default shape:

- latent count: 128;
- latent dimension: 128;
- heads: 4;
- latent self-attention blocks: 6;
- output queries: five source slots.

This keeps input cost roughly linear in frame count and makes source slots a
first-class output query.

Reference:

- Perceiver IO: https://arxiv.org/abs/2107.14795

### Slot-Attention Transformer

Encode frames with a transformer, then run iterative slot attention so the
slots compete for evidence in the shared mixture. Each slot emits one source
prediction. Temporal consistency losses discourage slot swaps.

Default shape:

- transformer encoder layers: 4;
- slot count: 5;
- slot iterations: 3;
- slot dimension: 128;
- heads: 4.

This maps naturally to source tracking because the output is a set of
instrument-like slots.

Reference:

- Slot Attention: https://arxiv.org/abs/2006.15055

### Efficient Attention Variants

Only consider these after the primary Dual-Path Transformer and Perceiver IO
models exist:

- Linformer-style projection attention for long inter-chunk attention.
- Longformer-style local plus sparse global attention for frame sequences.
- Reformer-style locality-sensitive hashing attention if memory dominates.
- Resource-efficient SepFormer-style reductions if transformer compute is too
  high.

These are optimization variants, not separate first-pass baselines.

## Training Objective

Use permutation-invariant source matching:

- Hungarian matching between predicted slots and true active sources.
- Activity loss: binary cross-entropy or focal loss.
- Family label loss: cross-entropy over instrument family.
- Identity loss: supervised or contrastive embedding loss so the same source
  stays close over time.
- Onset/offset loss: binary losses for attack/release frames.
- Temporal consistency loss: penalize unnecessary ID switches.
- Autoregressive robustness: feed previous predictions during training with
  scheduled sampling so the model learns to recover from imperfect prior
  predictions.

No display loss and no `SignalGridDrawer` metric.

## Validation

Primary metrics:

- frame-level activity F1 per source;
- instrument-family classification accuracy per active source;
- source-count accuracy per frame;
- ID switches per minute;
- track purity: percentage of a predicted ID's active frames matching one
  true source;
- track fragmentation: how often one true source is split across predicted
  IDs;
- onset and offset F1;
- hard-case accuracy for singles, duos, and trios.

Acceptance targets for the first useful V2:

- source-count accuracy >= 95% on singles;
- activity F1 >= 0.95 on singles, >= 0.85 on duos, >= 0.75 on trios;
- ID switches <= 1/minute on singles and handoffs;
- hard duo unison source-count accuracy >= 75%;
- no acceptance decision based on visual display metrics.

## Consequences

V2 turns source tracking into a supervised label-prediction problem with
known synthetic ground truth. This adds a dataset generator, label-only
benchmarking, and optional PyTorch attention models, while leaving the
existing `MusicAnalyzer` as the default runtime path until V2 beats it on
deterministic label suites.
