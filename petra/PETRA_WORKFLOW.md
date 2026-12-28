# PETRa Multilingual Audio Workflow Specification

This document defines the permanent end-to-end PETRa audio workflow enforced by `run_petra.py` and `petra/`.

## Authoritative Guide
- Source: `PETRa_Multilingual_Guide_v2.docx` (extracted UTF-8 text in `config/guide_extracted.txt`, SHA-256 tracked in `config/guide_meta.json`).
- The guide is authoritative over all transcription conventions, 8 Problems, 3 Notes, 4 Flags, binary `VERDICT`, `HESITATIONS FOUND`, `READING SUSPECTED`, `CONFIDENCE`, `CHECK`, and `REVIEW STATUS`.
- `<noise>...</noise>` and `<chatter>` are disabled unless `Marked speech` is explicitly selected.

## Stage 1 — Discovery, Download & Acoustic Pre-Inspection
1. Parse supplied Google Drive batch folder URLs in exact input order.
2. Enumerate each Drive folder via Drive API v3 (if credentials exist) or Drive DOM inspection (`data-id`, `data-tooltip`/`aria-label`), verifying `data-next-page-token` / `nextPageToken` absence so no items are silently capped.
3. Keep non-audio entries (e.g. `desktop.ini`) in exact order as `NOT TRANSCRIBED – [reason]`.
4. Store local binary downloads as `NN_<file_id>_<exact_filename>`, reject HTML/interstitial responses, and compute SHA-256 + MD5 hashes to detect identical duplicate uploads without omitting any section.
5. Run PyAV/NumPy acoustic pre-inspection on every audio file: exact duration (`MM:SS`), sample rate, channels, codec, `RMS dBFS`, `peak dBFS`, 16-bit clipping sample count, `0.1s` RMS low-energy intervals (`>5 s` pauses / `>10 s` silences), and acoustic floor discontinuities. Automatically generate 4x peak-safe `.wav` slices for low-RMS (`<-24 dBFS`) triggers.

## Stage 2 — Pass 1 Initial Native Listening
- Open every original audio file individually with native `read_file`.
- Record Pass 1 verbatim transcription, Problems, Notes, Flags, hesitations, reading suspicion, confidence, and `CHECK` uncertainties.

## Stage 3 — Pass 2 Blind Independent Audit
- Reopen every original recording independently via `read_file` without consulting Pass 1 output.
- Generate and listen to targeted peak-safe amplified `.wav` slices (`2x–8x`) for low-RMS clips, opening/closing edges, `>60 s` clips with `<=1` hesitation, and any suspected background speech, music, tone, cut-off, or noise.
- Compare Pass 1 vs Pass 2 only after blind evaluation is complete; classify disagreements as suspected false positives or suspected false negatives unless confirmed, and preserve unresolved items in `CHECK` + `Hold for review`.

## Stage 4 — Validation & Required Outputs
Enforced programmatically in `petra/schema.py` and `petra/pipeline.py`:
- Reject any completed clip lacking `audio_verified=True`, `pass1_completed=True`, `pass2_audit_completed=True`, and recorded `read_file` tool-call provenance.
- Reconcile total discovered entries == completed + failed + `AUDIO NOT VERIFIED`.
- Export three per-run artifacts under `output/` plus update the single cumulative master Word file:
  1. Combined per-run editable A4 `.docx` (`output/PETRa_<language>_<batches>_<UTC-date>_<run-id>.docx`).
  2. Machine-readable audit JSON (`output/PETRa_Audit_<run-id>.json`) with tool calls, hashes, acoustic stats, evidence, and Pass 1 vs Pass 2 metrics.
  3. Concise audit summary Markdown (`output/PETRa_Audit_Summary_<run-id>.md`).
  4. Cumulative all-batches master editable A4 `.docx` (`PETRa_All_Batches_Combined.docx` in repository root), updated automatically on every completed run without duplicating previously processed batches.

See also [PETRA_HANDOFF_PROMPT.txt](PETRA_HANDOFF_PROMPT.txt) for the portable self-contained execution prompt usable across new AGY chats or external CLI models.
