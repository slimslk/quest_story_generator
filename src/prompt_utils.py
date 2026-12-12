"""Shared prompt-template loading and text-tail utilities."""

import re
from pathlib import Path


def load_prompt(cfg, name):
    """Load a markdown prompt template from cfg['paths']['prompts_dir']."""
    return (Path(cfg["paths"]["prompts_dir"]) / name).read_text(encoding="utf-8").strip()


def render(template, **values):
    """Replace {{key}} placeholders in a prompt template."""
    for key, value in values.items():
        template = template.replace("{{" + key + "}}", str(value))
    return template


def prev_tail(text, max_sentences=3, max_chars=360):
    """Extract the trailing sentences of the last paragraph for page continuity."""
    text = (text or "").strip()
    if not text:
        return ""
    last_para = [p.strip() for p in re.split(r"\n\s*\n", text) if p.strip()][-1]
    sentences = re.split(r"(?<=[.!?])\s+", last_para)
    tail = " ".join(sentences[-max_sentences:]).strip()
    return tail[-max_chars:] if len(tail) > max_chars else tail
