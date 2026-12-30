# PETRa Tasks Index (Organized Chronologically)

All outputs (`petra/output/`) and working shards (`petra/work/`) are grouped into dated task folders while keeping core scripts, config, docs, and source audio directories in place so pipeline paths remain intact.

---

## 1. `2026-12-28_NotDone_and_KhmerNew`
- **Source audio:** `petra/not_done_clips/` (and reference docs in `petra/8 languages/`)
- **Outputs:** `petra/output/2026-12-28_NotDone_and_KhmerNew/`
  - `PETRa_8_Languages_Quality_Audit_Report.pdf`
  - `not_done_transcripts_all_8_languages.csv`
  - `newTranscriptions27.12/` (`PETRa_Khmer_khm_Khmr-BASE_New_395.docx`, `*_NotDone.docx`, `Vietnamese ـــــــــــ.docx`)
  - Audit JSONs & Summary MDs: Khmer New (395), Mandarin (9), Pashto (177), Shona (213), Somali (89), Tajik (19)
- **Work dir:** `petra/work/2026-12-28_NotDone_and_KhmerNew/khm_new_395/`

---

## 2. `2026-12-29_ToPostEdit`
- **Source audio:** `petra/to_post_edit/`
- **Outputs:** `petra/output/2026-12-29_ToPostEdit/`
  - `duplicates_vs_to_post_edit.csv`
  - Mandarin Chinese (3 clips) — DOCX, Audit JSON, Summary MD
  - Shona (33 clips) — DOCX, Audit JSON, Summary MD
  - Somali (125 clips) — DOCX, Audit JSON, Summary MD
  - Pashto (347 clips) — DOCX, Audit JSON, Summary MD
  - Tajik (387 clips, two-pass blind audit) — DOCX, Audit JSON, Summary MD
  - Vietnamese (369 clips, **Pass 1 only**) — DOCX, Audit JSON, Summary MD
- **Work dir:** `petra/work/2026-12-29_ToPostEdit/` (`tpe_cmn_3`, `tpe_sna_33`, `tpe_som_125`, `tpe_pbt_347`, `tpe_tgk_387`, `tpe_vie_369`)

---

## 3. `2026-12-30_NewAudioClips`
- **Source audio:** `petra/NewAudioClips12.30/` (archives + `extracted/`)
- **Outputs:** `petra/output/2026-12-30_NewAudioClips/`
  - Somali (10 clips, **Pass 1 only**) — DOCX, Audit JSON, Summary MD
  - Mandarin Chinese (27 clips, **Pass 1 only**) — DOCX, Audit JSON, Summary MD
  - Pashto (81 clips, **Pass 1 only**) — DOCX, Audit JSON, Summary MD
- **Work dir:** `petra/work/2026-12-30_NewAudioClips/` (`new_1230_som_10`, `new_1230_cmn_27`, `new_1230_pbt_81`)

---

## Core Repo Layout (Unchanged)
- `AGENTS.md` — mandatory PETRa workflow rules
- `petra/run_petra.py`, `petra/petra/`, `petra/config/`, `petra/tests/` — pipeline code, config, tests
- `petra/work/export_tpe_batch.py` — batch merge/export script (supports `--pass1-only`)
- `petra/PETRa_Multilingual_Guide_v2.docx`, `petra/PETRa_All_Batches_Combined.docx` — authoritative guide & cumulative doc
