# PETRa Multilingual Audio Automation

Permanent native AGY two-pass audio transcription, blind independent audit, acoustic pre-inspection, and combined Word report generator under `PETRa_Multilingual_Guide_v2.docx`.

See [AGENTS.md](AGENTS.md), [PETRA_WORKFLOW.md](PETRA_WORKFLOW.md), and [PETRA_HANDOFF_PROMPT.txt](PETRA_HANDOFF_PROMPT.txt) for the mandatory workflow and portable handoff prompt for new chats or external agents (e.g., Codex CLI).

## Key Capabilities
- **Exclusive Native AGY Audio**: Uses built-in AGY `read_file` audio listening exclusively; zero external AI APIs or `GEMINI_API_KEY` required.
- **Mandatory Two-Pass Blind Audit**: Enforces Pass 1 initial analysis + Pass 2 blind independent audit (with peak-safe `.wav` slicing/amplification for low-RMS `<-24 dB` or suspicious intervals) before DOCX export.
- **Language Independence**: Supports all languages in `PETRa_Multilingual_Guide_v2.docx` with isolated per-language profiles in `config/profiles/`.
- **Single Cumulative All-Batches DOCX + Per-Run Artifacts**:
  - Cumulative all-batches editable A4 `.docx`: `PETRa_All_Batches_Combined.docx` (automatically updated cleanly whenever new batches finish)
  - Per-run `.docx`: `output/PETRa_<language>_<batches>_<UTC-date>_<run-id>.docx`
  - Per-run audit JSON: `output/PETRa_Audit_<run-id>.json`
  - Per-run audit summary: `output/PETRa_Audit_Summary_<run-id>.md`

## Usage
Once setup (`bash setup.sh`) is complete, simply provide Google Drive batch folder link(s) in chat (plus optional language/workflow if not inferable), or run CLI preparation:

```bash
.venv/bin/python run_petra.py --links "<URL1>" "<URL2>" "<URL3>" --prepare-only
```

To download the generated `.docx` from GitHub Codespaces: open `output/` in Explorer, right-click the `.docx` file, and choose **Download...**.

## Tests
```bash
.venv/bin/pytest -v
```
