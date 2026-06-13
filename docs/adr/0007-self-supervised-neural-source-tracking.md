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

## Current Training Result

The first scaled label-only run used the dual-path transformer V2 trainer with
contiguous sequence training. It was run on 2026-06-13 with:

- epochs: 100;
- examples: 140 train, 35 validation, 35 test;
- sequence length: 8 frame endpoints, each with a 30 s context;
- model dimension: 64;
- batch size: 2;
- model parameters: 122,522;
- validation-tuned activity threshold: 0.20.

Artifacts:

- metrics: `runs/source_tracking_v2_100epoch/20260613-005927/metrics.json`;
- checkpoint: `runs/source_tracking_v2_100epoch/20260613-005927/checkpoint.pt`;
- log: `runs/source_tracking_v2_100epoch_logs/train_100epoch.log`.

Aggregate label-only metrics:

| split | loss | source count | activity F1 | family acc | ID switches/min | purity | fragmentation | onset F1 | offset F1 |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| train | 0.168 | 0.975 | 0.987 | 0.994 | 0.000 | 0.989 | 0.000 | 0.921 | 0.929 |
| validation | 0.204 | 0.986 | 0.995 | 0.920 | 0.000 | 0.962 | 0.000 | 0.943 | 0.971 |
| test | 0.167 | 0.989 | 0.991 | 0.971 | 0.000 | 1.000 | 0.000 | 0.943 | 0.914 |

Test metrics by suite:

| suite | source count | activity F1 | family acc | ID switches/min | purity |
| --- | ---: | ---: | ---: | ---: | ---: |
| `single_30s_all_families` | 0.950 | 0.953 | 1.000 | 0.000 | 1.000 |
| `sequential_handoff` | 0.975 | 0.987 | 0.800 | 0.000 | 1.000 |
| `duo_interleaved_hard` | 1.000 | 1.000 | 1.000 | 0.000 | 1.000 |
| `duo_unison_hard` | 1.000 | 1.000 | 1.000 | 0.000 | 1.000 |
| `trio_interleaved` | 1.000 | 1.000 | 1.000 | 0.000 | 1.000 |
| `trio_unison` | 1.000 | 1.000 | 1.000 | 0.000 | 1.000 |
| `noise_silence_decay` | 1.000 | 1.000 | 1.000 | 0.000 | 1.000 |

The aggregate test run clears the first-use activity, hard-duo, and identity
stability targets. The weakest remaining acceptance-relevant point is
single-source count accuracy at 0.950, which meets the target exactly but leaves
little margin. Sequential handoff family accuracy is also lower than the other
test suites at 0.800 and should be tracked in future runs.

## Consequences

V2 turns source tracking into a supervised label-prediction problem with
known synthetic ground truth. This adds a dataset generator, label-only
benchmarking, and optional PyTorch attention models, while leaving the
existing `MusicAnalyzer` as the default runtime path until V2 beats it on
deterministic label suites.
