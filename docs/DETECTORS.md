# Detector Reference

This document summarizes major deterministic detectors in `agent/analyzer.py`.

## Skill Corroboration

Checks whether skills listed in the skills section are backed by project-level details.

Example: `Kubernetes` is corroborated only when project text also contains details such as `pod`, `ingress`, `helm`, or `yaml`.

## Depth Density

Compares depth words against surface verbs.

- Depth words: version numbers, debugging, tuning, trade-offs, costs, scale
- Surface verbs: used, based on, integrated, called, wrapped

High surface count with low depth suggests API wrapping or shallow implementation.

## AI Professionalism

Counts domain-specific signals for:

- RAG: chunking, reranking, recall, embedding choices
- Fine-tuning: datasets, loss, epochs, evaluation
- Agents: tool calling, planning, memory, fallback
- Deployment: latency, token cost, limits, hallucination handling

Also detects weak-model usage in core high-stakes tasks such as fine-tuning or Agent judgment.

## Buzzword Inflation

Detects excessive use of frontier engineering jargon such as Prefix Caching, Cross-Encoder, DAG orchestration, exponential backoff, tracing, and checkpointing.

When high buzzword density appears together with weak model dependency or extreme surface-verb count, it is treated as evidence of inflated wording rather than real depth.

## Technology Anachronism

Detects old project timelines using technologies that were not available at that time. This is the only class of detector intended to support hard score caps because it is objectively impossible.

## Timeline and Responsibility

Focuses on project feasibility:

- Can the described scope fit the project duration?
- Are many high-seniority verbs used for short or shallow work?
- Are many independent projects claimed in the same period?

Identity labels like student or intern are not treated as fraud signals by themselves.
