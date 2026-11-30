import re
import sys
import time
from pathlib import Path
from pydantic import BaseModel, Field

from llm import load_config, chat_json


class Choice(BaseModel):
    label: str = Field(description="Imperative action, 2-8 words")
    leads_to_ending: bool = Field(
        description="True if this reckless or fatal action ends the story; False otherwise")


class Node(BaseModel):
    text: str = Field(description="Story page: 2-3 short paragraphs, second person present tense")
    summary: str = Field(description="1-2 short past-tense sentences (max 35 words) of what happened")
    facts: list[str] = Field(
        description="At most 3 new lasting plot facts (max 12 words each): items held/lost, "
                    "injuries, people met, secrets revealed. Empty list if none")
    choices: list[Choice] = Field(description="Reader choices; empty list if ending")
    is_ending: bool = Field(description="True if this page ends the story")


def load_prompt(cfg, name):
    return (Path(cfg["paths"]["prompts_dir"]) / name).read_text(encoding="utf-8").strip()


def render(template, **values):
    for key, value in values.items():
        template = template.replace("{{" + key + "}}", str(value))
    return template


def prev_tail(text, max_sentences=3, max_chars=360):
    text = (text or "").strip()
    if not text:
        return ""
    last_para = [p.strip() for p in re.split(r"\n\s*\n", text) if p.strip()][-1]
    sentences = re.split(r"(?<=[.!?])\s+", last_para)
    tail = " ".join(sentences[-max_sentences:]).strip()
    return tail[-max_chars:] if len(tail) > max_chars else tail


def build_messages(cfg, premise, path_summary, last_choice, force_ending,
                   prev_text="", facts=None):
    system = load_prompt(cfg, "system.md")
    style = load_prompt(cfg, "style.md")
    if style:
        system += "\n\nSTYLE:\n" + style

    if force_ending:
        task = load_prompt(cfg, "task_ending.md")
    else:
        task = render(load_prompt(cfg, "task_choice.md"),
                      n=cfg["story"]["choices_per_page"])

    if last_choice:
        choice_instruction = (
            f'The reader chose: "{last_choice}". Open immediately with this action and its '
            'direct result. Do not undo, skip, or paraphrase the previous page.')
    else:
        choice_instruction = "Opening page: establish the scene and immediate situation."

    user = render(load_prompt(cfg, "page.md"),
                  premise=premise,
                  path_summary=path_summary or "This is the opening page.",
                  facts="\n".join("- " + f for f in (facts or [])) or "None yet.",
                  previous_page=prev_tail(prev_text) or "None. This is the opening page.",
                  choice_instruction=choice_instruction,
                  task=task)
    return [{"role": "system", "content": system},
            {"role": "user", "content": user}]


def gen_node(cfg, premise, path_summary="", last_choice="", force_ending=False,
             prev_text="", facts=None, temp_bump=0.0):
    messages = build_messages(cfg, premise, path_summary, last_choice,
                              force_ending, prev_text, facts)
    node = chat_json(cfg, messages[0]["content"], messages[1]["content"], Node,
                     temp_bump=temp_bump)
    if force_ending:
        node.is_ending = True
        node.choices = []
    return node


if __name__ == "__main__":
    cfg = load_config()
    premise = sys.argv[1] if len(sys.argv) > 1 else \
        "You find a locked door in the cellar of your late grandfather's house."
    t = time.time()
    node = gen_node(cfg, premise)
    print(node.model_dump_json(indent=2))
    print(f"\n[time: {time.time() - t:.0f} s]")
