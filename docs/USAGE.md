# Usage Guide

## 1. Configure the LLM

Create `.env` from `.env.example` or enter values in the GUI.

Required fields:

- `LLM_BASE_URL`: OpenAI-compatible endpoint
- `LLM_API_KEY`: your API key
- `LLM_MODEL`: chat model name
- `LLM_VISION_MODEL`: optional vision model for image/PDF OCR workflows

The GUI persists settings locally under `~/.resume_agent/config.json`.

## 2. Single Resume Review

Run the GUI:

```bash
python gui.py
```

Use the **Single Review** tab to:

1. Enter target position and requirements.
2. Load a resume file.
3. Run parse/review/score/report steps.

## 3. Batch Review

Use the **Batch Review + Ranking** tab:

1. Create or select a project.
2. Add resume files or a folder.
3. Set the target position and optional requirements.
4. Start batch review.

Each project has this layout:

```text
projects/<project-name>/
  resumes/              # copied source resumes
  output/
    reports/            # per-resume PDF reports
    review_results.json # structured review results
    完整审查报告.md       # Markdown ranking summary
```

## 4. Resume and Result Management

- **Clear results** removes JSON/PDF/Markdown outputs while keeping resumes.
- **Retry failed** reruns only entries with errors.
- Batch mode skips resumes that already have successful results.

## 5. CLI

Interactive mode:

```bash
python cli.py
```

One-shot review:

```bash
python cli.py ./resume.pdf
```

Useful commands:

- `load <file>`
- `parse`
- `inspect`
- `score`
- `report <path>`
- `config`
- `set api_key <key>`

## 6. Build EXE

```bash
pip install pyinstaller
pyinstaller ResumeReviewAgent.spec
```

Do not include generated `dist/`, `build/`, `projects/`, or resume files in git.
