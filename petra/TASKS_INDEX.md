# PETRa Tasks Index (Organized by Workflow Type → Date)

All outputs (`petra/output/`) and working shards (`petra/work/`) are grouped by **workflow type first, then date** (`<Type>/<YYYY-MM-DD>/`). Core scripts, config, docs, and metadata files remain in place so pipeline paths stay intact.

---

## 1. `NotDone/2026-12-28`
- **Source metadata:** `petra/not_done_clips/` (audio removed; `manifest.csv` & `clips.csv` kept)
- **Outputs:** `petra/output/NotDone/2026-12-28/`
  - `PETRa_8_Languages_Quality_Audit_Report.pdf`
  - `not_done_transcripts_all_8_languages.csv`
  - `PETRa_Mandarin-Chinese_cmn_Hans-BASE_NotDone.docx`, Audit JSON & Summary MD (9 clips)
  - `PETRa_Pashto_pbt-AF_Arab-BASE_NotDone.docx`, Audit JSON & Summary MD (177 clips)
  - `PETRa_Shona_sna_Latn-BASE_NotDone.docx`, Audit JSON & Summary MD (213 clips)
  - `PETRa_Somali_som_Latn-BASE_NotDone.docx`, Audit JSON & Summary MD (89 clips)
  - `PETRa_Tajik_tgk_Cyrl-BASE_NotDone.docx`, Audit JSON & Summary MD (19 clips)
  - `Vietnamese ـــــــــــ.docx`

---

## 2. `KhmerNew/2026-12-28`
- **Outputs:** `petra/output/KhmerNew/2026-12-28/`
  - `PETRa_Khmer_khm_Khmr-BASE_New_395.docx`
  - `PETRa_Audit_Khmer_New_395_clips.json`
  - `PETRa_Audit_Summary_Khmer_New_395_clips.md`
- **Work dir:** `petra/work/KhmerNew/2026-12-28/khm_new_395/`

---

## 3. `ToPostEdit/2026-12-29`
- **Source metadata:** `petra/to_post_edit/manifest.csv` (audio removed)
- **Outputs:** `petra/output/ToPostEdit/2026-12-29/`
  - `duplicates_vs_to_post_edit.csv`
  - Mandarin Chinese (3 clips) — DOCX, Audit JSON, Summary MD
  - Shona (33 clips) — DOCX, Audit JSON, Summary MD
  - Somali (125 clips) — DOCX, Audit JSON, Summary MD
  - Pashto (347 clips) — DOCX, Audit JSON, Summary MD
  - Tajik (387 clips, two-pass blind audit) — DOCX, Audit JSON, Summary MD
  - Vietnamese (369 clips, **Pass 1 only**) — DOCX, Audit JSON, Summary MD
- **Work dir:** `petra/work/ToPostEdit/2026-12-29/` (`tpe_cmn_3`, `tpe_sna_33`, `tpe_som_125`, `tpe_pbt_347`, `tpe_tgk_387`, `tpe_vie_369`)

---

## 4. `NewAudioClips/2026-12-30`
- **Outputs:** `petra/output/NewAudioClips/2026-12-30/`
  - Somali (10 clips, **Pass 1 only**) — DOCX, Audit JSON, Summary MD
  - Mandarin Chinese (27 clips, **Pass 1 only**) — DOCX, Audit JSON, Summary MD
  - Pashto (81 clips, **Pass 1 only**) — DOCX, Audit JSON, Summary MD
- **Work dir:** `petra/work/NewAudioClips/2026-12-30/` (`new_1230_som_10`, `new_1230_cmn_27`, `new_1230_pbt_81`)

---

## Core Repo Layout (Unchanged)
- `AGENTS.md` — mandatory PETRa workflow rules
- `petra/run_petra.py`, `petra/petra/`, `petra/config/`, `petra/tests/` — pipeline code, config, tests
- `petra/work/export_tpe_batch.py` — batch merge/export script (supports `--pass1-only`)
- `petra/PETRa_Multilingual_Guide_v2.docx`, `petra/PETRa_All_Batches_Combined.docx` — authoritative guide & cumulative doc
