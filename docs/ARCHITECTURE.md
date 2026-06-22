# Architecture

ResumeProbe AI combines deterministic evidence extraction with LLM-based judgment.

## Pipeline

1. **Parse**
   - `agent/parser.py` extracts text from PDF/TXT/MD files.
   - It removes common PDF extraction noise such as hashes, watermarks, and OCR fragments.

2. **Code-level analysis**
   - `agent/analyzer.py` runs deterministic detectors.
   - Detectors report raw counts, examples, and snippets; they do not make final hiring decisions.

3. **Evidence brief**
   - `agent/inspector.py` builds a concise evidence brief from detector outputs.
   - The brief is prepended to LLM prompts to reduce hallucinated or overly surface-level judgments.

4. **LLM review**
   - The LLM reviews seven dimensions.
   - A second-round prompt cross-checks the first round while avoiding unnecessary over-penalization.

5. **Scoring**
   - `agent/scorer.py` synthesizes weighted dimension scores into a final recommendation.

6. **Reporting**
   - `agent/report.py` generates PDF reports.
   - Batch mode also writes JSON and Markdown summaries.

## Seven Dimensions

| Key | Dimension | Purpose |
|---|---|---|
| `match` | Role Match | Whether the resume supports the target role |
| `authenticity` | Experience Authenticity | Whether work/project claims are internally plausible |
| `depth` | Project Depth | Whether projects show real implementation depth |
| `credibility` | Data Credibility | Whether metrics have context and believable attribution |
| `education` | Education | School/major/degree fit |
| `formality` | Formality | Professionalism, wording, layout, exaggeration |
| `cost_performance` | Cost Performance | Hiring value relative to expected compensation |

## Detector Design Principles

- Detectors are **advisory** and report objective data only.
- The LLM keeps final scoring authority.
- Only objectively impossible technology anachronisms may be used as hard caps.
- Identity labels such as student, intern, or in-service postgraduate are not treated as fraud signals by themselves.

## Main Detectors

- Fingerprints of real work: parameters, trade-offs, meaningful metrics, diverse duties/stacks
- Skill stuffing and skill-to-project corroboration gaps
- Low information density
- Template and clone-like phrasing
- AI/RAG/fine-tuning/Agent depth signals
- Weak model dependency in core tasks
- Buzzword inflation
- Technology anachronisms
- Project timeline overlap and role-depth mismatch
