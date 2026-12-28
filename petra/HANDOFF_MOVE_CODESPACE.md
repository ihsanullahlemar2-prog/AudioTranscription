# PETRa Audio Audit — Handoff Prompt for New Chat / New Codespace

Use the sections below to move the current PETRa multilingual audio audit work cleanly to another AGY chat or another GitHub Codespace without losing progress.

---

## 1. What to Transfer to a New Codespace (Not in Git)

The repo is pushed to `origin/main` (latest pushed commit: **`9ec4aae`**, `https://github.com/ihsanullahlemar2-prog/AudioTranscription`).

The following operational files are **gitignored** (either oversized or mutable pipeline data). Copy them to the same relative paths in the new Codespace before starting the prompt below:

1. **In-progress work folder (if Mandarin is not yet finished/exported):**
   - `petra/work/mandarin_9/` (`mandarin_preinspect.json`, `pass1_all_9.jsonl`, `pass2_all_9.jsonl`, `amp_slices/`)
2. **Remaining audio clips:**
   - `petra/not_done_clips/cmn_Hans-BASE_Mandarin_9_clips/` (9 clips, 14 MB)
   - `petra/not_done_clips/tgk_Cyrl-BASE_Tajik_19_clips/` (19 clips, 156 MB)
   - `petra/not_done_clips/vie_Latn-BASE_Vietnamese_96_clips/` (96 clips, 103 MB)
   - `petra/not_done_clips/sna_Latn-BASE_Shona_213_clips/` (213 clips, 873 MB)
3. **Local config (optional, non-secret):**
   - `petra/config/project.json`

> **Already completed & in Git (`origin/main`):**
> - All pipeline code and docs under `petra/` (`PETRA_WORKFLOW.md`, `PETRA_PROGRESS.md`, `config/guide_extracted.txt`, `PETRa_Multilingual_Guide_v2.docx`, etc.)
> - `petra/8 languages/` and `petra/8 lang.zip`
> - Completed Somali reports: `petra/output/PETRa_Somali_som_Latn-BASE_NotDone.docx`, `PETRa_Audit_Somali_89_clips.json`, `PETRa_Audit_Summary_Somali_89_clips.md`
> - Completed Pashto reports: `petra/output/PETRa_Pashto_pbt-AF_Arab-BASE_NotDone.docx`, `PETRa_Audit_Pashto_177_clips.json`, `PETRa_Audit_Summary_Pashto_177_clips.md`

> **Skipped:**
> - **Ukrainian (`ukr_Cyrl-BASE_Ukrainian_118_clips`, 118 clips)** — user confirmed it is already completed outside this Codespace. Do NOT re-process Ukrainian. (Partial local shards `petra/work/ukrainian_118/` were stopped cleanly at Pass 1: 97/118, Pass 2: 36/118, 0 corrupt lines.)

> **Before copying `petra/work/<lang>/`:** Stop or wait for any running background subagents in the old chat so JSONL files are not mid-write when copied.

---

## 2. Copy-Paste Prompt for the New Chat / Codespace

````markdown
Resume the PETRa multilingual audio audit in `/workspaces/AudioTranscription` (repo `ihsanullahlemar2-prog/AudioTranscription`, branch `main`).

### Step 1 — Mandatory Reading (Before Processing Any Audio)
Read these files first and follow them strictly:
1. `AGENTS.md`
2. `petra/PETRA_WORKFLOW.md`
3. `petra/config/guide_extracted.txt`

### Step 2 — Current Status Snapshot (Verify Actual Disk Counts First!)
Check `petra/output/` and `petra/work/` to confirm live status before launching any work.

- **Somali (`som_Latn-BASE`, 89 clips):** **100% DONE** — exported under `petra/output/PETRa_Somali_som_Latn-BASE_NotDone.docx` (and `.json` / `_Summary_.md`). Committed in Git.
- **Pashto (`pbt-AF_Arab-BASE`, 177 clips):** **100% DONE** — exported under `petra/output/PETRa_Pashto_pbt-AF_Arab-BASE_NotDone.docx` (and `.json` / `_Summary_.md`). Committed in Git.
- **Ukrainian (`ukr_Cyrl-BASE`, 118 clips):** **SKIPPED** — already completed by the user outside this Codespace.
- **Mandarin Chinese (`cmn_Hans-BASE`, 9 clips):** **IN PROGRESS** under `petra/work/mandarin_9/` (pre-inspection complete; check `pass1_all_9.jsonl` and `pass2_all_9.jsonl` for completion).
- **Remaining queue (not yet started):**
  1. **Tajik (`tgk_Cyrl-BASE`, 19 clips)** — `petra/not_done_clips/tgk_Cyrl-BASE_Tajik_19_clips/`
  2. **Vietnamese (`vie_Latn-BASE`, 96 clips)** — `petra/not_done_clips/vie_Latn-BASE_Vietnamese_96_clips/`
  3. **Shona (`sna_Latn-BASE`, 213 clips)** — `petra/not_done_clips/sna_Latn-BASE_Shona_213_clips/`

### Step 3 — Mandatory Rules
- **Exclusive native AGY audio reading (`read_file`) ONLY.** Never request or use `GEMINI_API_KEY`, Gemini API, OpenAI API, Vertex AI, or any external AI API / Python ASR.
- Call `read_file` on **at most 3 audio files per turn** to avoid `omitted: unavailable` errors.
- If a recording is longer than 5 minutes, split it into `AudioOptions` windows (`0–300000` ms, `300000–end` ms).
- If `read_file` fails on a source format, convert locally to 16 kHz PCM `.wav` and retry.
- **Strict Pass 2 blindness:** Pass 2 subagents MUST NOT read, open, grep, or inspect any `pass1_*.jsonl` file. Listen to both the original audio AND the 4x peak-safe amplified `.wav` slice in `amp_slices/` whenever `low_rms_trigger` is `true` (`amplified_slice_inspected: true`).
- Low RMS alone (`<-24 dBFS`) is a trigger for Pass 2 amplification and examination, **NOT** automatic `Distorted`. Judge `Distorted` strictly by degraded intelligibility/quality.
- **Language independence:** Never reuse one language's script, filler inventory, numeral rule, or code-switch policy for another language. Follow the exact language section in `petra/config/guide_extracted.txt`:
  - **Mandarin (`cmn_Hans`)**: Simplified Chinese characters, spoken wording, `{...}` for genuine code-switches, `[...]` hesitations synced to `hesitations_found`.
  - **Tajik (`tgk_Cyrl`)**: Tajik Cyrillic orthography with Tajik-specific letters (never substitute Russian spelling or Persian Arabic script).
  - **Vietnamese (`vie_Latn`)**: Vietnamese Latin orthography with all vowel letters and tone diacritics intact.
  - **Shona (`sna_Latn`)**: Shona Latin orthography and dialect forms preserved; distinguish established borrowings from genuine code-switches.
- Every `yes` value in `problems`, `notes`, or `flags` MUST include timestamped evidence (`yes – ... (MM:SS)`).

### Step 4 — Workflow Per Language
1. Acoustic pre-inspection using `.venv/bin/python` (`av`, `numpy`, `soundfile`) — normalize integer PCM to `[-1, 1]` *before* averaging channels! Compute SHA-256/MD5 duplicates, duration, sample rate, channels, codec, `rms_dbfs`, `peak_dbfs`, `clipping_samples`, `0.1s` low-energy intervals (`>=4.5s`), and generate 4x peak-safe `.wav` slices for `rms_dbfs < -24.0`.
2. **Pass 1** (`pass1_*.jsonl`) with exact keys:
   `index`, `filename`, `duration`, `speaker`, `expected_language`, `language_basis`, `detected_language`, `transcription`, `problems` (exact 8 keys: `Unintelligible`, `Music`, `Audible speech`, `Silence over 10 s`, `Not one take`, `Distorted`, `Wrong language`, `Too short`), `verdict`, `notes` (exact 3 keys: `Pause over 5 s`, `Codeswitching`, `Noise`), `flags` (exact 4 keys: `Personal info`, `Offensive`, `Copyrighted`, `Public figure`), `hesitations_found` (int), `hesitations_note` (str), `reading_suspected` (str), `confidence` (`high`/`medium`/`low`), `check` (str), `review_status` (str), `pass1_completed` (`true`), `audio_verified` (`true`).
3. **Pass 2 blind audit** (`pass2_*.jsonl`) with the same keys except replace `pass1_completed` with `pass2_audit_completed` (`true`) and `amplified_slice_inspected` (bool).
4. Reconcile Pass 1 vs Pass 2 (classify disagreements as suspected FP/FN unless confirmed; preserve unresolved items in `CHECK` + `Hold for review`), validate all counts/keys/hesitation sync/timestamps, and export under `petra/output/`:
   - `PETRa_<Language>_<code_and_cat>_NotDone.docx`
   - `PETRa_Audit_<Language>_<N>_clips.json`
   - `PETRa_Audit_Summary_<Language>_<N>_clips.md`
5. Keep `.gitignore` excluding `not_done_clips/`, `share_for_colleague/`, `monograph/`, `*.crdownload`, and `**/config/project.json`. Force-add only the completed report files under `petra/output/` (`git add -f ...`), commit, `git pull --rebase`, and push to `origin/main`.
````
