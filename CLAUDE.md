# CLAUDE.md

## Communication style

This project's audio-analysis code (source discovery, beat tracking, ADRs
0004–0006) is dense with domain jargon. When discussing it, **every time you
use a jargon term, add a brief plain-English explanation in parentheses** at
first use in a response. This applies to terms like:

- blob (a single compact lump of energy in a spectrum)
- invariant (unchanged when the input is shifted, e.g. by pitch)
- blending (mixing a score into a combined similarity measure)
- gates (preconditions that must hold before a rule is allowed to act)
- metrical (relating to position within the musical bar/beat structure)
- rhythm slots / slot16 (the 16 sixteenth-note positions within a bar that
  events are assigned to)
- transposition (playing the same sound at a different pitch)
- |FFT| (the magnitude of a Fourier transform — captures the shape of a
  pattern while discarding its position)
- episodic leaders (cluster representatives whose loudness drops to near
  silence between events, i.e. they sound in bursts rather than continuously)
- envelope correlation ceiling (a maximum allowed similarity between two
  sources' loudness-over-time curves before a merge is blocked)
- common fate (the grouping principle that things whose loudness rises and
  falls together belong to the same source)
- NMF component/template (one of the building-block spectra the audio is
  decomposed into; a template is its frequency fingerprint)
- comb / harmonic comb (the regularly spaced spikes of a pitched note's
  spectrum — energy at the fundamental f0 and its integer multiples 2f0,
  3f0, …; on a log-frequency axis the comb translates as a rigid pattern
  when the pitch changes)
- formant (a fixed resonance of the instrument body or vocal tract that
  boosts whatever frequencies fall near it, independent of the note being
  played; it stays at constant frequency while the pitch moves underneath)
- strata (the distinct frequency layers of one instrument's sound that
  behave differently under a pitch change — the moving stratum is the
  harmonic comb that tracks the note; the stationary strata are formant
  regions and attack/breath/pick noise that stay put)
- stratified score / two-term model (a same-instrument timbre test that
  splits a template into a shared stationary part `S` (elementwise minimum
  of the two templates) plus moving residuals that must align under a
  bounded log-frequency shift; `_strat_sim` in music_analyzer.py)
- register (which part of the frequency range a sound occupies — a kick
  lives low, a ping lives high; "register-disjoint" means two templates sit
  more than the bounded shift apart and cannot be transpositions)
- co-onset / co-offset (whether two components start, or stop, at the same
  times — measured as the cosine of their attack/release trains; used to
  bind strata of one note that envelope correlation can't, since strata
  ramp together at the attack before energy-trading kicks in)
- explaining-away (NMF's tendency, once a note's total energy is steady, to
  shuffle energy between the components that describe it — which makes
  co-sounding strata of one note look anti-correlated during sustain)

Prefer plain language where a jargon term isn't load-bearing.
