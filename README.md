# ResumeProbe AI

ResumeProbe AI is a Python desktop/CLI tool for reviewing technical resumes with an OpenAI-compatible LLM. It focuses on AI/LLM engineering resumes and tries to separate real project depth from keyword stuffing, tutorial-like projects, weak technical choices, and inflated wording.

> The project is designed for recruiter-side screening assistance. It is not a replacement for interviews, reference checks, or human judgment.

## Features

- **GUI + CLI**: Tkinter desktop UI for batch screening and a CLI for one-off reviews.
- **Seven scoring dimensions**: role match, authenticity, project depth, data credibility, education, formality, and cost-performance.
- **Batch projects**: each project stores copied resumes, JSON results, PDF reports, and a Markdown summary under `projects/<name>/`.
- **Resume parsing**: supports PDF, TXT, MD, and image-based workflows depending on model capability.
- **PDF reports**: generates per-candidate PDF reports with scores, red flags, highlights, and hiring suggestions.
- **Heuristic evidence brief**: deterministic detectors report objective counts to the LLM, reducing over-trust in polished wording.
- **LLM provider agnostic**: uses the OpenAI Python SDK and supports OpenAI-compatible endpoints.

## What It Checks

ResumeProbe combines LLM review with code-level evidence detectors:

- Skill stuffing and skill-to-project corroboration gaps
- Real-work fingerprints: parameters, trade-offs, meaningful metrics, diverse duties, diverse stacks
- Low information density and template-like writing
- AI/RAG/fine-tuning/Agent depth signals
- Pure API wrapping patterns
- Weak model dependency in core high-stakes tasks
- Buzzword inflation: excessive frontier terms used to mask shallow implementation
- Technology anachronisms, such as claiming a project used a framework before its public release
- Project timeline and work-history consistency, focusing on project feasibility rather than student/worker identity labels

## Installation

```bash
git clone https://github.com/<your-user>/resumeprobe-ai.git
cd resumeprobe-ai
python -m venv .venv
.venv\Scripts\activate  # Windows
# source .venv/bin/activate  # macOS/Linux
pip install -r requirements.txt
```

## Configuration

Copy `.env.example` to `.env` and fill your own API key:

```ini
LLM_BASE_URL=https://open.bigmodel.cn/api/coding/paas/v4
LLM_API_KEY=your_api_key_here
LLM_MODEL=GLM-5
LLM_VISION_MODEL=GLM-5
LLM_TIMEOUT=180
```

No API key is committed to this repository. The GUI also lets you enter and persist configuration locally in `~/.resume_agent/config.json`.

## Run

### GUI

```bash
python gui.py
```

### CLI

```bash
python cli.py
python cli.py path/to/resume.pdf
```

## Build Windows EXE

```bash
pip install pyinstaller
pyinstaller ResumeReviewAgent.spec
```

The built executable is generated under `dist/ResumeReviewAgent/`.

## Repository Layout

```text
agent/
  analyzer.py      # deterministic resume evidence detectors
  config.py        # prompts and scoring dimension definitions
  inspector.py     # LLM review orchestration + evidence brief
  llm.py           # OpenAI-compatible API wrapper
  parser.py        # PDF/TXT/MD parsing and extraction noise handling
  report.py        # PDF report generation
  scorer.py        # final score synthesis
  storage.py       # local config/result persistence
gui.py             # Tkinter desktop app
cli.py             # interactive CLI
review_imported_resumes.py  # batch-review script
qq_import_recent.py          # optional mailbox import helper
ResumeReviewAgent.spec       # PyInstaller spec
docs/             # usage and design documentation
```

## Privacy and Security

- Do **not** commit `.env`, resume PDFs, generated reports, or review result JSON.
- The default `.gitignore` excludes resumes, logs, output directories, build artifacts, and local configuration.
- If you use mailbox import helpers, review all downloaded files before sharing or committing anything.

## Limitations

- The tool reviews claims in resumes; it cannot prove truth without interviews or external verification.
- Heuristic detectors may produce false positives/negatives and are intentionally treated as evidence, not hard verdicts.
- Model behavior depends on the configured LLM and prompt-following quality.

## License

MIT. See `LICENSE`.
