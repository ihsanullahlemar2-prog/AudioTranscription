# PETRa Multilingual Audio Audit — New Codespace Prompt (Fetch Newly Added Clips & Process)

Copy and paste the prompt below into your new Codespace + AGY chat.

---

````markdown
# PETRa Multilingual Audio Audit — Fetch & Process Newly Added Clips

Work in `/workspaces/AudioTranscription` (repo `ihsanullahlemar2-prog/AudioTranscription`, branch `main`).

## 1. Mandatory Reading (Before Processing Any Audio)
Read and strictly follow these files first:
1. `AGENTS.md`
2. `petra/PETRA_WORKFLOW.md`
3. `petra/config/guide_extracted.txt`

## 2. Sync Repo & Build the Deduplication Baseline
1. Run `git pull --rebase origin main`.
2. Build the complete set of already-seen clip IDs from:
   - `/workspaces/AudioTranscription/petra/not_done_clips/manifest.csv`
   - `/workspaces/AudioTranscription/petra/not_done_clips/*/clips.csv`
   - `/workspaces/AudioTranscription/petra/output/PETRa_Audit_*.json` (for already-audited batches: Mandarin 9, Pashto 177, Shona 213, Somali 89, Tajik 19)
3. **Why**: Any newly added clips on the source portal will be **completely new and NOT marked as done**. You MUST compare every discovered clip's `id` (and `pair` + audio hash) against `/workspaces/AudioTranscription/petra/not_done_clips` so zero previously downloaded or audited clips are duplicated.

## 3. Fetch Only Newly Added Clips from the Source Portal
1. Log into `https://mdc-dataset-toolbox-ifuhj.ondigitalocean.app/app/petrabench` using **Python + Playwright + headless Chrome** and the Codespace secrets (`MDC_USER`, `MDC_PASS` from `/workspaces/.codespaces/shared/user-secrets-envs.json` or env vars).
   - If a CAPTCHA, 2FA, or anti-bot gate appears, stop immediately and ask me to complete it.
2. Enumerate **both** queues on `petrabench` across all language pairs (from `/app/mdcbenchcollector/api/dashboard` and `/app/petrabench/api/review-options`):
   - **Queue A (Editor-reviewed / pending admin review):** For each `(pair, editor)` in `GET /app/petrabench/api/review-options`, paginate `POST /app/petrabench/api/batch` with `{"pair": pair, "review_of": editor, "exclude": exclude}` until `items` is empty.
   - **Queue B (Unassigned / not-yet-post-edited, e.g. Khmer `khm_Khmr-BASE`):** For every language pair in `/app/mdcbenchcollector/api/dashboard`, paginate `POST /app/petrabench/api/batch` with `{"pair": pair, "exclude": exclude}` (omitting `review_of`) until `items` is empty.
3. Filter out every clip whose `id` already exists in `/workspaces/AudioTranscription/petra/not_done_clips/manifest.csv` or `/workspaces/AudioTranscription/petra/not_done_clips/*/clips.csv`.
4. Download **only the newly added / unseen clips** from `/app/petrabench/audio/<id>` into `/workspaces/AudioTranscription/petra/not_done_clips_new/<lang_dir>/` (keeping a clean `manifest.csv` and per-language `clips.csv` for the new batch).
   - Reject any HTML/interstitial responses and verify every downloaded file is non-empty and decodable.
   - Compute SHA-256 and MD5 hashes and confirm no exact binary duplicates exist against previously downloaded clips.
   - Report the exact per-language count of newly added clips (separating Queue A vs Queue B) before starting audio processing (and ask whether to also finish any remaining older clips like Vietnamese `96` if needed).

## 4. Mandatory Two-Pass PETRa Workflow (Per Language Batch)

### Stage A — Acoustic Pre-Inspection
Run `.venv/bin/python` (`av`, `numpy`, `soundfile`) on each new language folder:
- Normalize integer PCM to `[-1, 1]` **before** averaging channels.
- Record `index`, `filename`, `path`, `sha256`, `md5`, `duplicate_of`, `duration_s`, `duration` (`MM:SS`), `sample_rate`, `channels`, `codec`, `rms_dbfs`, `peak_dbfs`, `clipping_samples`, `low_rms_trigger` (`rms_dbfs < -24.0`), and `low_energy_intervals` (`0.1 s` frame RMS, intervals `>= 4.5 s`).
- Generate 4x peak-safe amplified `.wav` slices in `amp_slices/` for every clip with `rms_dbfs < -24.0`.

### Stage B — Pass 1: Initial Native Listening (`pass1_shard_*.jsonl`)
- **Exclusive native AGY `read_file` ONLY** (at most **3 audio files per turn**). **NEVER** request or use `GEMINI_API_KEY`, Gemini API, OpenAI API, Vertex AI, or Python ASR.
- For recordings >5 minutes, read in `AudioOptions` windows (`0–300000` ms, `300000–end` ms). If `read_file` fails on a source format, convert locally to 16 kHz PCM `.wav` and retry.
- Follow `petra/config/guide_extracted.txt` independently for each language (never reuse one language's script, filler inventory, numeral rule, or code-switch policy for another).
- Output exact JSONL keys per clip:
  `index`, `filename`, `duration`, `speaker`, `expected_language`, `language_basis`, `detected_language`, `transcription`, `problems` (exact 8 keys: `Unintelligible`, `Music`, `Audible speech`, `Silence over 10 s`, `Not one take`, `Distorted`, `Wrong language`, `Too short`), `verdict`, `notes` (exact 3 keys: `Pause over 5 s`, `Codeswitching`, `Noise`), `flags` (exact 4 keys: `Personal info`, `Offensive`, `Copyrighted`, `Public figure`), `hesitations_found` (int, synced to exact `[...]` count), `hesitations_note` (str, required for `>60 s` clips with `<=1` hesitation), `reading_suspected` (str), `confidence` (`high`/`medium`/`low`), `check` (str), `review_status` (str), `pass1_completed` (`true`), `audio_verified` (`true`).
- Every `yes` in `problems`, `notes`, or `flags` MUST include timestamped evidence (`yes – ... (MM:SS)`).
- Low RMS alone (`<-24 dBFS`) is a trigger for Pass 2 amplification, **NOT** automatic `Distorted`; judge `Distorted` strictly by actual degraded intelligibility/quality.

### Stage C — Pass 2: Blind Independent Audit (`pass2_shard_*.jsonl`)
- **STRICT BLINDNESS**: Pass 2 subagents MUST NOT read, open, grep, or inspect any `pass1_*.jsonl` file.
- Re-listen to every original clip via `read_file` (at most 3 audio files per turn), AND listen to the 4x peak-safe amplified `.wav` slice whenever `amp_slice` is present (`amplified_slice_inspected: true`, otherwise `false`).
- Write the exact same JSONL schema, replacing `pass1_completed` with `pass2_audit_completed: true` and `amplified_slice_inspected` (bool).

### Stage D — Reconcile, Validate & Export
- Compare Pass 1 vs Pass 2 only after both passes are complete.
- Classify Pass 1 vs Pass 2 disagreements as suspected false positives or suspected false negatives unless independently confirmed, and preserve all unresolved items in `CHECK` + `Hold for review`.
- Validate:
  - Total discovered entries == completed + `AUDIO NOT VERIFIED`
  - Exact index coverage `1..N`, exact schema keys, `hesitations_found == [...]` count, and timestamped evidence on all `yes` items
- Export per language under `petra/output/`:
  1. `PETRa_<Language>_<code_and_cat>_New_<UTC-date>.docx` (A4 editable Word document)
  2. `PETRa_Audit_<Language>_New_<N>_clips.json`
  3. `PETRa_Audit_Summary_<Language>_New_<N>_clips.md`

## 5. Push Deliverables to GitHub
- Keep `.gitignore` excluding raw audio (`not_done_clips*/`), `work/`, etc.
- Force-add (`git add -f`) the exported `.docx`, `.json`, and `.md` reports under `petra/output/` plus the new `manifest.csv` and per-language `clips.csv` files, commit, `git pull --rebase origin main`, and `git push origin main`.
````
