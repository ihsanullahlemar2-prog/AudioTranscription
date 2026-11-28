# AGENTS.md — Mandatory PETRa Multilingual Audio Workflow

All agents operating in this repository MUST follow these permanent rules for every PETRa audio batch.

## 1. Exclusive Native AGY Audio Processing
- Use built-in native AGY audio reading (`read_file`) exclusively for audio listening and evaluation.
- **NEVER** request `GEMINI_API_KEY` or any external AI API key, and **NEVER** invoke Gemini API, Google AI Studio, Vertex AI, OpenAI API, or any paid external inference service.
- Use local Python (`av`/PyAV, `numpy`, `scipy`, `soundfile`, `imageio-ffmpeg`, VAD) strictly for supporting acoustic measurements and peak-safe WAV slicing.
- If `read_file` fails on a source format, convert locally to 16 kHz PCM `.wav` (`prepare_wav_fallback`) and retry. If actual audio remains inaccessible, mark the clip `AUDIO NOT VERIFIED – [reason]` and never fabricate transcripts, timestamps, or evaluations.

## 2. Mandatory Two-Pass Processing
Every recording in every batch MUST undergo two independent audio passes before final export (never skip a clip due to similarity to neighbors):
1. **PASS 1 — INITIAL ANALYSIS**: Open the complete original audio via `read_file`, produce verbatim transcription, evaluate all 8 Problems, all Notes and Flags, count hesitations, evaluate suspected reading, and record confidence, timestamped evidence, and uncertainties.
2. **PASS 2 — BLIND INDEPENDENT AUDIT**: Reopen the original recording (plus peak-safe amplified `.wav` slices for low-RMS `<-24 dBFS` clips, `>60 s` clips with `<=1` hesitation, or suspicious intervals) and independently assess it *before* consulting Pass 1 results. Compare Pass 1 vs Pass 2 only afterward, resolve missed findings/unsupported claims, and preserve unresolved disagreements in `CHECK`.

## 3. Anti-Hallucination & Acoustic Classification
- Evaluate every recording strictly on its own audio evidence; never copy findings from adjacent clips or target any acceptance/rejection rate.
- Low RMS alone (`<-24 dBFS`) is a trigger for Pass 2 amplification and examination, **NOT** automatic `Distorted`. Judge `Distorted` only by actual degraded intelligibility or quality per `PETRa_Multilingual_Guide_v2.docx`.
- Distinguish ordinary room hum from reportable `Noise`; do not automatically treat sounds audible only under extreme amplification as reportable problems.
- Distinguish `Audible speech` (clear second voice/device speech), `Music` (any audible music/singing/melodic ringtone), notification tones (`Noise: Machine`), and mechanical noise.
- Describe Pass 1 vs Pass 2 disagreements as suspected false positives or suspected false negatives unless independently confirmed.

## 4. Language Independence
- Never reuse one language's script, dictionary, filler inventory, numeral rule, or code-switch policy for another language.
- Persist confirmed language profiles under `config/profiles/<language>.json`; reset unconfirmed language-specific fields when switching languages unless explicitly supplied.
- Read `PETRA_WORKFLOW.md` and `config/guide_extracted.txt` before processing.
