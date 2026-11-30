import json
import os
import re
import sys

import yaml

VERSION_RE = re.compile(r"^v(\d+)$", re.I)


def sanitize_story_name(name):
    s = (name or "").strip().lower()
    s = re.sub(r"[^a-z0-9._-]+", "-", s)
    s = re.sub(r"-{2,}", "-", s).strip("-._")
    return s or "story"


def load_story_file(path):
    """Load a story prompt file (.yaml/.yml or .json).

    Expected fields:
      premise: str (required)
      out_name: str (optional; aliases: dir, name, slug; defaults to file stem)
      genre: str (optional; overrides plan.genre for this run only)
      seed: int (optional; overrides plan.seed for this run only)
    """
    if not os.path.exists(path):
        sys.exit(f"Story prompt file not found: {path}")
    with open(path, encoding="utf-8") as f:
        if path.lower().endswith(".json"):
            data = json.load(f)
        else:
            data = yaml.safe_load(f)
    if not isinstance(data, dict):
        sys.exit(f"Invalid story prompt file (expected key/value mapping): {path}")

    premise = str(data.get("premise") or data.get("prompt") or "").strip()
    if not premise:
        sys.exit(f"Story prompt file missing required 'premise' field: {path}")

    raw_name = (
        data.get("out_name")
        or data.get("dir")
        or data.get("name")
        or data.get("slug")
        or os.path.splitext(os.path.basename(path))[0]
    )
    out = {
        "premise": premise,
        "out_name": sanitize_story_name(str(raw_name)),
        "story_file": os.path.abspath(path),
    }
    if data.get("genre"):
        out["genre"] = str(data["genre"]).strip()
    if data.get("seed") is not None:
        out["seed"] = int(data["seed"])
    if data.get("style_file"):
        out["style_file"] = str(data["style_file"]).strip()
    return out


def apply_style_file(cfg, style_file=None, story_file=None):
    """Merge a modular style YAML/JSON preset into cfg['images'] and cfg['video']."""
    path = (style_file or "").strip()
    if not path and story_file:
        spec = load_story_file(story_file)
        path = (spec.get("style_file") or "").strip()
    if not path:
        return None
    if not os.path.exists(path):
        sys.exit(f"Style preset file not found: {path}")
    with open(path, encoding="utf-8") as f:
        data = json.load(f) if path.lower().endswith(".json") else yaml.safe_load(f)
    if not isinstance(data, dict):
        sys.exit(f"Invalid style preset file: {path}")

    imgs = cfg.setdefault("images", {})
    imgs["style_name"] = str(data.get("name") or os.path.splitext(os.path.basename(path))[0]).strip()
    imgs["style_file"] = os.path.abspath(path)
    for k, v in (data.get("images") or {}).items():
        imgs[k] = v

    vid = cfg.setdefault("video", {})
    for k, v in (data.get("video") or {}).items():
        if isinstance(v, dict) and isinstance(vid.get(k), dict):
            vid[k] = {**vid[k], **v}
        else:
            vid[k] = v
    return imgs["style_name"]


def list_versions(story_root):
    """Return sorted list of (num, label, full_path) for vN subdirectories."""
    if not os.path.isdir(story_root):
        return []
    found = []
    for entry in os.listdir(story_root):
        full = os.path.join(story_root, entry)
        if not os.path.isdir(full):
            continue
        m = VERSION_RE.match(entry)
        if m:
            num = int(m.group(1))
            found.append((num, f"v{num}", full))
    found.sort(key=lambda item: item[0])
    return found


def normalize_version_arg(version):
    if version is None:
        return None
    s = str(version).strip().lower()
    if not s:
        return None
    if s.isdigit():
        return f"v{int(s)}"
    m = VERSION_RE.match(s)
    if m:
        return f"v{int(m.group(1))}"
    sys.exit(f"Invalid --version value '{version}'. Use e.g. 'v1' or '1'.")


def resolve_plan_output(cfg, *, story_file=None, out_name=None, version=None,
                        resume=False, audit_only=False, premise_arg=None):
    """Resolve effective premise, output directory, story metadata, and config overrides.

    When --story or --out-name is provided:
      - Outputs go into <out_dir>/<story_name>/v{N}/
      - By default (new bible run), creates the next version v{N+1}
      - With --resume or --audit-only (without explicit --version), selects the latest v{N}
      - With --version vK, selects <out_dir>/<story_name>/vK
    When neither --story nor --out-name is provided:
      - Preserves legacy behavior using <out_dir>/ directly.
    """
    story_spec = load_story_file(story_file) if story_file else {}
    effective_premise = (premise_arg or story_spec.get("premise") or "").strip()
    effective_name = (
        sanitize_story_name(out_name) if out_name
        else story_spec.get("out_name")
    )

    if story_spec.get("genre"):
        cfg.setdefault("plan", {})["genre"] = story_spec["genre"]
    if "seed" in story_spec:
        cfg.setdefault("plan", {})["seed"] = story_spec["seed"]

    base_out = cfg["paths"]["out_dir"]
    ver_label = normalize_version_arg(version)

    if not effective_name:
        if ver_label:
            sys.exit("--version requires --story or --out-name.")
        return {
            "out_dir": base_out,
            "story_name": "",
            "version": "",
            "premise": effective_premise,
            "story_file": story_spec.get("story_file", ""),
        }

    story_root = os.path.join(base_out, effective_name)
    versions = list_versions(story_root)

    if ver_label:
        target_dir = os.path.join(story_root, ver_label)
        chosen_ver = ver_label
    elif resume or audit_only:
        if not versions:
            sys.exit(
                f"No existing versions found in {story_root}. "
                f"Run without --resume/--audit-only first to create v1."
            )
        _, chosen_ver, target_dir = versions[-1]
    else:
        next_num = (versions[-1][0] + 1) if versions else 1
        chosen_ver = f"v{next_num}"
        target_dir = os.path.join(story_root, chosen_ver)

    return {
        "out_dir": target_dir,
        "story_name": effective_name,
        "version": chosen_ver,
        "premise": effective_premise,
        "story_file": story_spec.get("story_file", ""),
    }


def resolve_story_output(cfg, *, story_file=None, out_name=None, version=None, plan_override=None):
    """Resolve plan.json path and target out_dir for write_story.py."""
    base_out = cfg["paths"]["out_dir"]

    if plan_override:
        p = os.path.abspath(plan_override)
        return p, os.path.dirname(p)

    story_spec = load_story_file(story_file) if story_file else {}
    effective_name = (
        sanitize_story_name(out_name) if out_name
        else story_spec.get("out_name")
    )
    ver_label = normalize_version_arg(version)

    if not effective_name:
        if ver_label:
            sys.exit("--version requires --story or --out-name.")
        return os.path.join(base_out, "plan.json"), base_out

    story_root = os.path.join(base_out, effective_name)
    versions = list_versions(story_root)
    if ver_label:
        target_dir = os.path.join(story_root, ver_label)
    else:
        if not versions:
            sys.exit(f"No versions found in {story_root}. Run src/make_plan.py first.")
        _, _, target_dir = versions[-1]

    return os.path.join(target_dir, "plan.json"), target_dir
