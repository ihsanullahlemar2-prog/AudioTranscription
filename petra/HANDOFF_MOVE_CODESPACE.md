# PETRa Audio Audit — Handoff Prompt for New Chat / New Codespace

Use the sections below to move the current PETRa multilingual audio audit work cleanly to another AGY chat or another GitHub Codespace without losing progress.

---

## 1. What to Transfer to a New Codespace (Not in Git)

The repo is pushed to `origin/main` at commit **`7ae5ff9`** (`https://github.com/ihsanullahlemar2-prog/AudioTranscription`).

The following operational files are **gitignored** (either oversized or mutable pipeline data). Copy them to the same relative paths in the new Codespace before starting the prompt below:

1. **Ukrainian in-progress work (critical — keeps completed shards):**
   - `petra/work/ukrainian_118/` (all `pass1_shard_*.jsonl`, `pass2_shard_*.jsonl`, `ukrainian_preinspect.json`, and `amp_slices/`)
2. **Audio clips needed for remaining work:**
   - `petra/not_done_clips/ukr_Cyrl-BASE_Ukrainian_118_clips/` (118 clips, ~667 MB — required to finish Ukrainian)
   - *(Optional if you also want the colleague's 337 clips or backup)*: other folders under `petra/not_done_clips/` and `petra/share_for_colleague/`
3. **Local config (optional, non-secret):**
   - `petra/config/project.json`

> **Already committed in Git (`origin/main` at `7ae5ff9`):**
> - All pipeline code and docs under `petra/` (`PETRA_WORKFLOW.md`, `PETRA_PROGRESS.md`, `config/guide_extracted.txt`, `PETRa_Multilingual_Guide_v2.docx`, etc.)
> - `petra/8 languages/` and `petra/8 lang.zip`
> - Completed Somali reports: `petra/output/PETRa_Somali_som_Latn-BASE_NotDone.docx`, `PETRa_Audit_Somali_89_clips.json`, `PETRa_Audit_Summary_Somali_89_clips.md`
> - Completed Pashto reports: `petra/output/PETRa_Pashto_pbt-AF_Arab-BASE_NotDone.docx`, `PETRa_Audit_Pashto_177_clips.json`, `PETRa_Audit_Summary_Pashto_177_clips.md`

> **Before copying `petra/work/ukrainian_118/`:** Stop or wait for any running background subagents in the old chat so JSONL files are not mid-write when copied, then verify line counts in the new Codespace.

---

## 2. Copy-Paste Prompt for the New Chat / Codespace

````markdown
Resume the PETRa multilingual audio audit in `/workspaces/AudioTranscription` (repo `ihsanullahlemar2-prog/AudioTranscription`, branch `main`, starting from commit `7ae5ff9` or later).

### Step 1 — Mandatory Reading (Before Processing Any Audio)
Read these files first and follow them strictly:
1. `AGENTS.md`
2. `petra/PETRA_WORKFLOW.md`
3. `petra/config/guide_extracted.txt`

### Step 2 — Current Status Snapshot (Verify Actual Disk Counts First!)
Run a quick Python check on `petra/work/ukrainian_118/*.jsonl` to get exact live unique indices and ensure 0 corrupt JSON lines before launching any work.

Baseline status at handoff time:
- **Somali (`som_Latn-BASE`, 89 clips):** **100% DONE** — Pass 1 + Pass 2 blind audit + exported under `petra/output/PETRa_Somali_som_Latn-BASE_NotDone.docx` (and `.json` / `_Summary_.md`). Committed in Git.
- **Pashto (`pbt-AF_Arab-BASE`, 177 clips):** **100% DONE** — Pass 1 + Pass 2 blind audit + exported under `petra/output/PETRa_Pashto_pbt-AF_Arab-BASE_NotDone.docx` (and `.json` / `_Summary_.md`). Committed in Git.
- **Ukrainian (`ukr_Cyrl-BASE`, 118 clips):** **IN PROGRESS** under `petra/work/ukrainian_118/`:
  - `pass1_shard_01_30.jsonl`: 9/30 valid (indices `1–9` done; `10–30` remaining)
  - `pass1_shard_31_60.jsonl`: 26/30 valid (indices `31–56` done; `57–60` remaining)
  - `pass1_shard_61_90.jsonl`: 30/30 valid (COMPLETE)
  - `pass1_shard_91_118.jsonl`: 28/28 valid (COMPLETE)
  - `pass2_shard_01_30.jsonl`: 0/30 (not started)
  - `pass2_shard_31_60.jsonl`: 0/30 (not started)
  - `pass2_shard_61_90.jsonl`: 0/30 (not started)
  - `pass2_shard_91_118.jsonl`: 10/28 valid (indices `91–100` done; `101–118` remaining)
- **Colleague Part 1 (`petra/share_for_colleague/`, 337 clips):** Shona (213), Vietnamese (96), Tajik (19), Mandarin (9) — assigned to colleague, not processed here.

### Step 3 — Mandatory Rules
- **Exclusive native AGY audio reading (`read_file`) ONLY.** Never request or use `GEMINI_API_KEY`, Gemini API, OpenAI API, Vertex AI, or any external AI API / Python ASR.
- Call `read_file` on **at most 3 audio files per turn** to avoid `omitted: unavailable` errors.
- Clip **#023** (~06:11, >5 min) must be read in two `AudioOptions` windows: `StartTime=0, EndTime=300000` and `StartTime=300000, EndTime=372000`.
- If `read_file` fails on a source format, convert locally to 16 kHz PCM `.wav` and retry.
- **Strict Pass 2 blindness:** Pass 2 subagents MUST NOT read, open, grep, or inspect any `pass1_shard_*.jsonl` file. Listen to both the original audio AND the 4x peak-safe amplified `.wav` slice in `petra/work/ukrainian_118/amp_slices/` whenever present (`amplified_slice_inspected: true`).
- Low RMS alone (`<-24 dBFS`) is a trigger for Pass 2 amplification and examination, **NOT** automatic `Distorted`. Judge `Distorted` strictly by degraded intelligibility/quality.
- **Ukrainian orthography:** Ukrainian Cyrillic only; preserve `і`, `ї`, `є`, `ґ` and apostrophe; do NOT translate Russian code-switches — wrap genuine switches in `{...}` with no language label; mark hesitations in `[...]` and sync `hesitations_found` to exact `[...]` count; numbers in digits; `expected_language: "Ukrainian"`, `language_basis: "metadata"`.
- Every `yes` value in `problems`, `notes`, or `flags` MUST include timestamped evidence (`yes – ... (MM:SS)`).

### Step 4 — Resume Remaining Ukrainian Shards (Append Only — Never Overwrite Existing Lines!)
Based on the live JSONL check in Step 2, launch parallel subagents only for missing indices:
- **Pass 1 missing indices** → append to existing `pass1_shard_*.jsonl` with exact keys:
  `index`, `filename`, `duration`, `speaker`, `expected_language`, `language_basis`, `detected_language`, `transcription`, `problems` (exact 8 keys: `Unintelligible`, `Music`, `Audible speech`, `Silence over 10 s`, `Not one take`, `Distorted`, `Wrong language`, `Too short`), `verdict`, `notes` (exact 3 keys: `Pause over 5 s`, `Codeswitching`, `Noise`), `flags` (exact 4 keys: `Personal info`, `Offensive`, `Copyrighted`, `Public figure`), `hesitations_found` (int), `hesitations_note` (str), `reading_suspected` (str), `confidence` (`high`/`medium`/`low`), `check` (str), `review_status` (str), `pass1_completed` (`true`), `audio_verified` (`true`).
- **Pass 2 blind audit missing indices** → write/append to `pass2_shard_*.jsonl` with the exact same keys except replace `pass1_completed` with `pass2_audit_completed` (`true`) and `amplified_slice_inspected` (bool).

### Step 5 — Reconcile, Validate, Export, and Push
Once all 118 unique indices exist cleanly in both Pass 1 and Pass 2 shards:
1. Reconcile Pass 1 vs Pass 2 per clip; classify disagreements as suspected false positives or suspected false negatives unless independently confirmed; preserve unresolved items in `CHECK` + `Hold for review`.
2. Verify all 118 clips have `audio_verified=true`, `pass1_completed=true`, `pass2_audit_completed=true`, exact 8 Problems / 3 Notes / 4 Flags, synced hesitation counts, and valid timestamps (never exceeding clip duration).
3. Export under `petra/output/`:
   - `PETRa_Ukrainian_ukr_Cyrl-BASE_NotDone.docx`
   - `PETRa_Audit_Ukrainian_118_clips.json`
   - `PETRa_Audit_Summary_Ukrainian_118_clips.md`
4. Keep `.gitignore` excluding `not_done_clips/`, `share_for_colleague/`, `monograph/`, `*.crdownload`, and `**/config/project.json`. Force-add only the 3 completed Ukrainian report files under `petra/output/` (`git add -f ...`), commit, pull `--rebase`, and push to `origin/main`.
````
