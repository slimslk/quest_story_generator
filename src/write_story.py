import argparse
import json
import os
import re
import sys
import time

from prompt_utils import load_prompt, render, prev_tail
from llm import load_config, chat_text
from make_plan import (
    MOVE_VERB_RE,
    OBSTACLE_NOUNS,
    REOPEN_VERB_RE,
    _ungrounded_choice_nouns,
    _unheld_possession_in_text,
    _unique_object_heads,
    _via_anchor_terms,
    branch_history,
    chain_for,
    content_stems,
    extract_opened_obstacles,
    norm,
    text_mentions_name,
    text_mentions_object,
)
from story_paths import apply_style_file, resolve_story_output
from storyboard import attach_baseline_storyboard, save_storyboard

PAST_RE = re.compile(
    r"\byou\s+(?:were|was|stood|felt|saw|heard|had|did|could|walked|reached|"
    r"turned|stepped|pushed|pulled|grabbed|opened|closed|looked|ran|fell|tried)\b",
    re.I,
)
META_RE = re.compile(
    r"(?:what\s+do\s+you\s+do\??|^\s*\*{0,2}the\s+end\*{0,2}\s*$|"
    r"^\s*(?:choice\s*\d+|option\s*\d+|\d+[.)])\s*[:\-]?\s+\S|"
    r"^\s*#+\s*page\b|^\s*\[\d{2}:\d{2})",
    re.I | re.M,
)
INLINE_CHOICE_RE = re.compile(
    r"\b(?:"
    r"(?:decision|choice|choose|choosing|torn)\s+between\b|"
    r"two\s+(?:choices|options|paths|realities|possibilities|ways\s+forward)\b|"
    r"offering\s+two\b|"
    r"(?:you\s+(?:can|could|must)|for\s+you\s+to)\s+either\b|"
    r"to\s+either\b[^.!?]{3,90}\bor\b"
    r")",
    re.I,
)
PROSE_PICKUP_RE = re.compile(
    r"\b(?:pick(?:s|ed)?\s+up|grab(?:s|bed)?|take(?:s)?|took|pull(?:s|ed)?\s+(?:out|free)|"
    r"yank(?:s|ed)?|lift(?:s|ed)?|catch(?:es)?|caught|find(?:s)?|found|snatch(?:es|ed)?|"
    r"pocket(?:s|ed)?|scoop(?:s|ed)?|slide(?:s)?\s+(?:free\s+)?into\s+your|"
    r"(?:hands?|gives?|tosses?|passes?)\b[^.!?]{0,25}\b(?:to\s+you|into\s+your))\b",
    re.I,
)
MUTE_SPEECH_RE = re.compile(
    r"\b(?:shouts?|whispers?|says?|said|speaks?|spoke|mutters?|hisses?|screams?|yells?|calls?\s+out|asks?|tells?|growls?)\b",
    re.I,
)
PROSE_WIDE_OPEN_RE = re.compile(
    r"\b(?:stands?|hangs?|lies?|swings?|is|now)\s+(?:wide\s+open|open\s+now|completely\s+open)\b",
    re.I,
)
PROSE_SHUT_BEHIND_RE = re.compile(
    r"\b(?:slams?\s+shut|swings?\s+shut|snaps?\s+shut|shuts?\s+behind\s+you|"
    r"locks?\s+(?:shut|behind\s+you)|seals?\s+(?:shut|behind\s+you|the\s+corridor))\b",
    re.I,
)
PROSE_REUNLOCK_RE = re.compile(
    r"\b(?:unlocks?|inserts?\s+(?:the\s+)?(?:\w+\s+)?key|slams?\s+(?:the\s+)?(?:\w+\s+)?key|"
    r"slides?\s+(?:the\s+)?(?:\w+\s+)?key|twists?\s+(?:the\s+)?(?:\w+\s+)?key|"
    r"turns?\s+(?:the\s+)?(?:\w+\s+)?key)\b",
    re.I,
)
PREMATURE_LOSS_RE = re.compile(
    r"\b(?:slips?\s+from\s+your\s+(?:grip|hand|hands|fingers)|"
    r"falls?\s+from\s+your\s+(?:grip|hand|hands|fingers)|"
    r"you\s+drop\b|shatters?\s+(?:on|against|into)\b|evaporat(?:es?|ing)\b|"
    r"(?:one\s+)?final\s+drop\b)\b",
    re.I,
)
LANDMARK_PHRASE_RE = re.compile(
    r"\b([a-z]{3,}\s+(?:door|gate|wallpaper|staircase|stairs|pedestal|mosaic|"
    r"bookshelf|shelves|grate|hatch|trapdoor|ramp|chains|mirrors?|altar|vent|archway))\b",
    re.I,
)
CHAR_INTRO_RE = re.compile(
    r"\b(?:emerges?|steps?\s+(?:out|from|forward|into\s+view)|appears?|arrives?|"
    r"materializes?|rushes?\s+(?:in|out|from)|creeps?\s+(?:out|from)|stumbles?\s+(?:out|in)|"
    r"rises?\s+(?:from|up)|bursts?\s+(?:out|from)|slips?\s+from|looms?\s+from|"
    r"lurks?|waits?\s+(?:by|near|in|behind)|slumped|crouched|standing\s+(?:in|by|near|beside|ahead|before)|"
    r"revealing|into\s+view|from\s+(?:the\s+)?(?:shadows?|darkness|behind|above|below|under)|"
    r"(?:you\s+)?(?:spot|notice|see|hear)\b|a\s+figure\b)",
    re.I,
)
ENDING_CLIFFHANGER_RE = re.compile(
    r"\b(?:"
    r"(?:wrenching|kicks?|prying|pulls?|pushes?)\s+(?:it|the\s+(?:door|trapdoor|hatch|gate))\s+open|"
    r"revealing\s+(?:a\s+)?(?:narrow\s+)?(?:passage|steps|darkness|tunnel|corridor)|"
    r"as\s+you\s+(?:descend|step\s+(?:into|toward|inside)|enter)|"
    r"what\s+(?:comes|happens)\s+next|remains?\s+to\s+be\s+seen"
    r")\b",
    re.I,
)
ENDING_BAD_FATE_RE = re.compile(
    r"\b(?:"
    r"dead|die|dies|dying|lifeless|bleed(?:s|ing)?\s+out|last\s+breath|final\s+breath|"
    r"swallows?\s+you|consumes?\s+you|drags?\s+you|seals?\s+your\s+fate|"
    r"bound|chained|trapped|imprisoned|prisoner|captured|arrested|helpless|defeated|"
    r"empty-handed|never\s+(?:leave|escape|wake|return)|life\s+(?:drains?|fades?|leaves?)|"
    r"slips?\s+away|goes?\s+still|eyes?\s+(?:wide|glassy|unblinking)|"
    r"(?:curse|trap|lockdown|infection|virus|darkness)\s+(?:is\s+complete|claims?|consumes?|catches\s+up|takes?\s+you)|"
    r"fall\s+into\s+darkness|destroyed|erased|lost\s+forever"
    r")\b",
    re.I,
)
ENDING_FINAL_FATE_RE = re.compile(
    r"\b(?:"
    r"(?:curse|spell|lockdown|cycle|nightmare)\s+(?:is\s+broken|breaks?|fades?|lifts?|shatters?|vanishes?|ends?|remains?)|"
    r"(?:healed|cured|quenched|lifted|broken|revealed|completed|accomplished|vanquished|banished|destroyed)|"
    r"free(?:d|dom)?|victory|triumph|saved|survives?|escapes?|safe|home|dawn|sunrise|"
    r"walks?\s+away|rides?\s+away|leaves?\s+[\w\s]{1,20}\s+behind|finally\s+over|at\s+peace|"
    r"still\s+alive|lives?\s+on|truth\s+(?:is\s+)?(?:out|known|exposed)|"
    r"forever|empty-handed|bound|trapped|imprisoned|captured|dead|dies?|lifeless|haunted|"
    r"wanders?|exiled|consumes?|claims?|never\s+returns?|sealed\s+shut|slams?\s+shut"
    r")\b",
    re.I,
)
QUOTE_RE = re.compile(r'"[^"]*"|“[^”]*”')
SHORTS_WPS = 2.20

DEFAULT_VIDEO_SPEC = {
    "aspect_ratio": "9:16",
    "resolution": [1080, 1920],
    "fps": 30,
    "video_codec": "libx264",
    "audio_codec": "aac",
    "audio_lufs": -14.0,
    "safe_zone_px": {"top": 250, "bottom": 420, "left": 80, "right": 150},
    "min_duration_sec": 62,
    "target_duration_sec": [68, 84],
    "max_duration_sec": 88,
    "words_per_sec": 2.20,
    "choice_card_sec": 11,
    "ending_card_sec": 6,
    "hero_i2v_frames": "all",
}


def video_spec(cfg=None):
    raw = (cfg or {}).get("video") or {}
    spec = {**DEFAULT_VIDEO_SPEC, **raw}
    spec["safe_zone_px"] = {**DEFAULT_VIDEO_SPEC["safe_zone_px"], **(raw.get("safe_zone_px") or {})}
    return spec


def _word_budget(role, vcfg):
    wps = float(vcfg.get("words_per_sec", SHORTS_WPS))
    card_sec = float(vcfg.get("choice_card_sec", 6) if role == "live" else vcfg.get("ending_card_sec", 5))
    min_dur = float(vcfg.get("min_duration_sec", 62))
    max_dur = float(vcfg.get("max_duration_sec", 88))
    tgt = vcfg.get("target_duration_sec", [68, 84])
    tgt_lo_sec = float(tgt[0]) if isinstance(tgt, (list, tuple)) and len(tgt) >= 2 else min_dur + 6
    tgt_hi_sec = float(tgt[1]) if isinstance(tgt, (list, tuple)) and len(tgt) >= 2 else max_dur - 4

    min_words = max(45, int(round(max(15.0, min_dur - card_sec) * wps)))
    max_words = max(min_words + 25, int(round(max(25.0, max_dur - card_sec) * wps)))
    tgt_lo_w = max(min_words + 4, int(round(max(18.0, tgt_lo_sec - card_sec) * wps)))
    tgt_hi_w = min(max_words - 4, int(round(max(22.0, tgt_hi_sec - card_sec) * wps)))
    return min_words, tgt_lo_w, tgt_hi_w, max_words, card_sec


def _visited_places(nodes, node):
    visited = set()
    if not nodes or not node:
        return visited
    cur = node.get("parent")
    seen = set()
    while cur and cur in nodes and cur not in seen:
        seen.add(cur)
        loc = (nodes[cur].get("beat") or {}).get("location", "")
        if loc:
            visited.add(norm(loc))
        cur = nodes[cur].get("parent")
    return visited


def _upcoming_destination_places(bible, node, nodes=None):
    """Bible places (other than current & already-visited rooms) explicitly named in upcoming choices."""
    if not node or node.get("role") != "live":
        return []
    cur_norm = norm((node.get("beat") or {}).get("location", ""))
    visited = _visited_places(nodes, node)
    choices_blob = " ".join(c.get("label", "") for c in node.get("choices", [])).lower()
    if not choices_blob:
        return []
    dests = []
    for pl in bible.get("places", []):
        pname = pl.get("name", "")
        pn = norm(pname)
        if not pn or pn == cur_norm or pn in visited:
            continue
        if re.search(rf"\b{re.escape(pn)}\b", choices_blob):
            dests.append(pname)
    return dests


def log(cfg, level, msg):
    if cfg.get("verbosity", 1) >= level:
        print(msg, flush=True)


def plan_path(cfg, override=None):
    return override or os.path.join(cfg["paths"]["out_dir"], "plan.json")


def story_path(cfg):
    return os.path.join(cfg["paths"]["out_dir"], "story.json")


def save(cfg, story):
    os.makedirs(cfg["paths"]["out_dir"], exist_ok=True)
    tmp = story_path(cfg) + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(story, f, ensure_ascii=False, indent=2)
    os.replace(tmp, story_path(cfg))


def normalize_prose(text):
    text = (text or "").strip()
    text = re.sub(r"^```[a-z]*\s*|\s*```$", "", text, flags=re.I)
    text = re.sub(r"</p>\s*<p>", "\n\n", text, flags=re.I)
    text = re.sub(r"<[^>]+>", "", text)
    text = re.sub(r"^\s*(?:#+\s*.*|page\s+n?\d+.*|short\s+n?\d+.*)\n+", "", text, flags=re.I)
    paras = [re.sub(r"\s*\n\s*", " ", p).strip() for p in re.split(r"\n\s*\n", text)]
    paras = [p for p in paras if p]
    return "\n\n".join(paras), paras


def shingles(text, n=6):
    w = re.findall(r"[a-z']+", text.lower())
    return {" ".join(w[i:i + n]) for i in range(len(w) - n + 1)}


def too_similar(new, prev, limit=0.18):
    if not prev:
        return False
    a, b = shingles(new), shingles(prev)
    return bool(a) and len(a & b) / len(a) > limit


def _strip_dialogue(text):
    return QUOTE_RE.sub(" ", text)


def _mentions_character(text, char_name):
    if text_mentions_name(text, char_name):
        return True
    parts = [p for p in re.findall(r"[A-Za-z]+", char_name) if p.lower() not in ("the", "a", "an")]
    if len(parts) >= 2 and len(parts[0]) >= 4:
        return text_mentions_name(text, parts[0])
    return False


def _split_sentences(text):
    return [s.strip() for s in re.split(r"(?<=[.!?])\s+", text.strip()) if s.strip()]


def _fmt_ts(sec):
    sec = max(0, int(sec))
    return f"{sec // 60:02d}:{sec % 60:02d}"


def _beat_roles(role, story_slots):
    if role == "live":
        full = ["hook", "orientation", "discovery", "interaction", "escalation", "complication", "cliffhanger"]
    else:
        full = ["hook", "approach", "discovery", "turning_point", "escalation", "climax", "resolution"]
    if story_slots <= 1:
        return [full[0]]
    if story_slots == len(full):
        return list(full)
    if story_slots < len(full):
        # Always keep opening (first) and closing (last) beat roles
        if story_slots == 2:
            return [full[0], full[-1]]
        mid_pool = full[1:-1]
        need = story_slots - 2
        step = len(mid_pool) / need
        mids = [mid_pool[min(len(mid_pool) - 1, int(i * step))] for i in range(need)]
        return [full[0], *mids, full[-1]]
    extra = [f"escalation_{i}" for i in range(2, story_slots - len(full) + 2)]
    return full[:-1] + extra + [full[-1]]


def split_frames(paragraphs, node, n_frames=8, vcfg=None):
    """Map story paragraphs into exactly n_frames Shorts slots:
    (n_frames - 1) sequential visual beats with estimated spoken timing +
    1 final choice/ending card frame."""
    vcfg = vcfg or DEFAULT_VIDEO_SPEC
    wps = float(vcfg.get("words_per_sec", SHORTS_WPS))
    n_frames = max(2, int(n_frames))
    story_slots = n_frames - 1
    chunks = [p.strip() for p in paragraphs if p.strip()]

    while len(chunks) > story_slots and len(chunks) >= 2:
        best_i = min(
            range(len(chunks) - 1),
            key=lambda i: len(chunks[i].split()) + len(chunks[i + 1].split()),
        )
        chunks[best_i] = chunks[best_i] + " " + chunks[best_i + 1]
        del chunks[best_i + 1]

    while len(chunks) < story_slots:
        splittable = [
            (i, _split_sentences(c)) for i, c in enumerate(chunks)
            if len(_split_sentences(c)) >= 2
        ]
        if not splittable:
            break
        idx, sents = max(splittable, key=lambda pair: len(chunks[pair[0]].split()))
        mid = max(1, len(sents) // 2)
        chunks[idx:idx + 1] = [" ".join(sents[:mid]), " ".join(sents[mid:])]

    roles = _beat_roles(node["role"], len(chunks))

    frames = []
    cur_sec = 0.0
    for i, c in enumerate(chunks):
        dur = round(max(4.0, len(c.split()) / wps), 1)
        brole = roles[min(i, len(roles) - 1)]
        end_sec = round(cur_sec + dur, 1)
        frames.append({
            "index": i + 1,
            "kind": "story",
            "beat_role": brole,
            "start_sec": round(cur_sec, 1),
            "end_sec": end_sec,
            "duration_sec": dur,
            "text": c,
        })
        cur_sec = end_sec

    last_sents = _split_sentences(chunks[-1]) if chunks else []
    cue = last_sents[-1] if last_sents else ""
    if node["role"] == "live":
        card_dur = float(vcfg.get("choice_card_sec", 6))
        end_sec = round(cur_sec + card_dur, 1)
        frames.append({
            "index": len(frames) + 1,
            "kind": "choice",
            "beat_role": "choice_card",
            "start_sec": round(cur_sec, 1),
            "end_sec": end_sec,
            "duration_sec": card_dur,
            "cue": cue,
            "choices": [c["label"] for c in node.get("choices", [])],
        })
    else:
        card_dur = float(vcfg.get("ending_card_sec", 5))
        end_sec = round(cur_sec + card_dur, 1)
        frames.append({
            "index": len(frames) + 1,
            "kind": "ending",
            "beat_role": "ending_card",
            "role": node["role"],
            "start_sec": round(cur_sec, 1),
            "end_sec": end_sec,
            "duration_sec": card_dur,
            "cue": cue,
        })
    return frames


def _other_room_exclusives(bible, cur_loc, allowed_blob):
    """Map room-exclusive 2-word landmarks from OTHER places to their owning place name."""
    cur_norm = norm(cur_loc)
    cur_desc = ""
    for pl in bible.get("places", []):
        if norm(pl["name"]) == cur_norm:
            cur_desc = f"{pl.get('description', '')} {pl.get('connection', '')}".lower()
            break

    allowed_lower = (allowed_blob or "").lower() + " " + cur_desc
    cur_phrases = {m.group(1).lower() for m in LANDMARK_PHRASE_RE.finditer(allowed_lower)}

    exclusive = {}
    for pl in bible.get("places", []):
        if norm(pl["name"]) == cur_norm:
            continue
        for m in LANDMARK_PHRASE_RE.finditer(pl.get("description", "")):
            phrase = m.group(1).lower()
            if phrase not in cur_phrases and phrase not in allowed_lower:
                exclusive[phrase] = pl["name"]
    return exclusive


def prose_problems(text, paragraphs, node, prev_text, bible, nodes=None, entry_line="", cfg=None):
    p = []
    vcfg = video_spec(cfg)
    n_frames = int(((cfg or {}).get("images") or {}).get("frames_per_node", 8))
    story_slots = max(2, n_frames - 1)
    min_words, tgt_lo_w, tgt_hi_w, max_words, card_sec = _word_budget(node["role"], vcfg)
    min_dur = int(vcfg.get("min_duration_sec", 62))
    max_dur = int(vcfg.get("max_duration_sec", 88))
    wps = float(vcfg.get("words_per_sec", SHORTS_WPS))

    words = len(text.split())
    est_dur = round(words / wps + card_sec, 1)
    if words < min_words or est_dur < min_dur:
        p.append(
            f"too short for monetization ({words} words, ~{est_dur:.0f}s; MUST be {tgt_lo_w}-{tgt_hi_w} words "
            f"for a {min_dur}-{max_dur}s Short — expand concrete visual beats and sensory actions)"
        )
    elif words > max_words or est_dur > max_dur:
        p.append(
            f"too long for Reels/Shorts ceiling ({words} words, ~{est_dur:.0f}s; tighten to {tgt_lo_w}-{tgt_hi_w} words "
            f"to stay strictly under {max_dur}s)"
        )

    min_paras = max(3, story_slots - 2)
    max_paras = story_slots + 2
    if len(paragraphs) < min_paras or len(paragraphs) > max_paras:
        p.append(f"paragraph count ({len(paragraphs)}; write {story_slots} visual beats separated by blank lines)")

    if not re.search(r"\b(?:you|your|you're|you've|you'll)\b", text, re.I):
        p.append("must be written in second person ('you')")

    narration = _strip_dialogue(text)
    if len(PAST_RE.findall(narration)) >= 2:
        p.append("past tense in narration (use present tense throughout)")

    if too_similar(text, prev_text):
        p.append("repeats previous page")

    if META_RE.search(text):
        p.append("contains meta-commentary, header, timestamps, or inline choices")

    if node["role"] == "live" and INLINE_CHOICE_RE.search(narration):
        p.append(
            "summarizes upcoming choices in prose (remove 'decision between / two paths / either...or' "
            "and end on a pure visual moment)"
        )

    bt = node["beat"]
    cur_loc = bt.get("location", "")
    beat_ev = bt.get("event", "")
    missing_chars = [c for c in bt.get("characters", []) if not _mentions_character(text, c)]
    if missing_chars:
        p.append("missing character(s): " + ", ".join(missing_chars))

    unique_heads = _unique_object_heads(bible)
    missing_gains = [
        g for g in bt.get("gains", [])
        if not text_mentions_object(text, g, unique_heads)
    ]
    if missing_gains:
        p.append("missing picked-up item(s): " + ", ".join(missing_gains))

    # Reject unplanned bible objects hallucinated into the scene
    allowed_objs = set(node.get("inventory", [])) | set(bt.get("objects", [])) | set(bt.get("gains", []))
    context_blob = " ".join(
        [node.get("via", ""), beat_ev, entry_line]
        + [c.get("label", "") for c in node.get("choices", [])]
    )
    for o in bible.get("objects", []):
        if text_mentions_object(context_blob, o["name"], unique_heads):
            allowed_objs.add(o["name"])
    extra_objs = [
        o["name"] for o in bible.get("objects", [])
        if o["name"] not in allowed_objs and text_mentions_object(text, o["name"], unique_heads)
    ]
    if extra_objs:
        p.append("unplanned item mentioned (remove it): " + ", ".join(extra_objs))

    # Reject claiming reader already owns an item not in incoming inventory
    inv_in = set(node.get("inventory", []))
    gains_here = set(bt.get("gains", []))
    unheld_owned = []
    premature_gain_owned = []
    nar_sents = _split_sentences(narration)
    for o in bible.get("objects", []):
        oname = o["name"]
        if oname in inv_in:
            continue
        if oname not in gains_here:
            if _unheld_possession_in_text(narration, oname, unique_heads):
                unheld_owned.append(oname)
        else:
            picked = False
            for sent in nar_sents:
                if not text_mentions_object(sent, oname, unique_heads):
                    continue
                if PROSE_PICKUP_RE.search(sent):
                    picked = True
                    continue
                if not picked and _unheld_possession_in_text(sent, oname, unique_heads):
                    premature_gain_owned.append(oname)
                    break
    if unheld_owned:
        p.append(
            "claims reader already holds unheld item not in inventory (remove 'your/in your pocket/you clutch'): "
            + ", ".join(unheld_owned)
        )
    if premature_gain_owned:
        p.append(
            "treats newly gained item as already held before showing you pick it up: "
            + ", ".join(premature_gain_owned)
        )

    # Frame 1 / opening paragraph MUST establish entering a NEW room when location changed
    pid = node.get("parent")
    parent_loc = ""
    if nodes is not None and pid and pid in nodes and nodes[pid].get("beat"):
        parent_loc = nodes[pid]["beat"].get("location", "")
    moved_room = bool(parent_loc and cur_loc and norm(parent_loc) != norm(cur_loc))
    entered_new_room = False
    if moved_room and paragraphs:
        p0_l = paragraphs[0].lower()
        cur_n = norm(cur_loc)
        has_room_name = bool(cur_n and re.search(rf"\b{re.escape(cur_n)}\b", p0_l))
        has_entry_verb = bool(MOVE_VERB_RE.search(p0_l) or re.search(r"\b(?:emerge|arrive|reach|push\s+open|open)\b", p0_l))
        if has_room_name and has_entry_verb:
            entered_new_room = True
        else:
            p.append(
                f"new room transition missing in opening paragraph "
                f"(sentence 1 must explicitly show you entering {cur_loc} before acting inside it)"
            )

    # Frame 1 / opening paragraph MUST directly continue the reader's chosen action (via)
    via = (node.get("via") or "").strip()
    if via and paragraphs:
        p0 = paragraphs[0]
        p0_l = p0.lower()
        via_anchors = _via_anchor_terms(via, bible)
        # If Frame 1 already explicitly enters the new room, don't require repeating generic "passage"
        if entered_new_room:
            via_anchors = [a for a in via_anchors if a not in ("passage", "corridor", "hallway")]
        via_objs = [o["name"] for o in bible.get("objects", []) if text_mentions_object(via, o["name"], unique_heads)]
        via_chars = [c["name"] for c in bible.get("characters", []) if _mentions_character(via, c["name"])]
        hit_anchor = any(re.search(rf"\b{re.escape(a)}s?\b", p0_l) for a in via_anchors)
        hit_obj = any(text_mentions_object(p0, on, unique_heads) for on in via_objs)
        hit_char = any(_mentions_character(p0, cn) for cn in via_chars)
        hit_stem = bool(content_stems(via) & content_stems(p0))
        if via_anchors and not hit_anchor and not hit_obj and not entered_new_room:
            p.append(
                f"opening paragraph ignores the reader's chosen action '{via}' "
                f"(must open directly with: {', '.join(via_anchors[:2])})"
            )
        elif not (hit_anchor or hit_obj or hit_char or hit_stem or entered_new_room):
            p.append(f"opening paragraph ignores the reader's chosen action '{via}'")

    # Enforce mute character trait (never give dialogue/speech verbs to a mute character)
    mute_chars = [
        c["name"] for c in bible.get("characters", [])
        if re.search(r"\bmute\b", c.get("role", ""), re.I)
    ]
    if mute_chars:
        mute_spoke = []
        last_char = None
        all_char_names = [c["name"] for c in bible.get("characters", [])]
        for sent in _split_sentences(text):
            mentioned = [cn for cn in all_char_names if _mentions_character(sent, cn)]
            if mentioned:
                last_char = mentioned[-1]
            has_speech = bool(
                (MUTE_SPEECH_RE.search(sent) and not re.search(
                    r"\b(?:does\s+not|doesn't|do\s+not|cannot|can't|never|refuses?\s+to|unable\s+to)\s+(?:speak|say|whisper|shout|utter)\b",
                    sent,
                    re.I,
                ))
                or QUOTE_RE.search(sent)
            )
            if not has_speech:
                continue
            for mc in mute_chars:
                if mc in mute_spoke:
                    continue
                if _mentions_character(sent, mc) or (
                    last_char == mc and not mentioned and re.search(r"\b(?:she|he|they)\b", sent, re.I)
                ):
                    mute_spoke.append(mc)
        if mute_spoke:
            p.append(
                "mute character speaks (use silent gestures/expressions instead of speech/dialogue): "
                + ", ".join(mute_spoke)
            )

    # Reject wrong bible place names not justified by beat/choices/passage
    place_map = {pl["name"]: pl for pl in bible.get("places", [])}
    cur_pl = place_map.get(cur_loc, {})
    place_allowed_blob = f"{context_blob} {cur_pl.get('description', '')} {cur_pl.get('connection', '')}".lower()
    wrong_places = []
    for pl in bible.get("places", []):
        pname = pl["name"]
        pn = norm(pname)
        if not pn or pn == norm(cur_loc):
            continue
        if re.search(rf"\b{re.escape(pn)}\b", narration.lower()) and pn not in place_allowed_blob:
            wrong_places.append(pname)
    if wrong_places:
        p.append(
            f"wrong room name mentioned (scene is in {cur_loc}, remove reference to): "
            + ", ".join(wrong_places)
        )

    # Reject distinctive landmarks that belong strictly to OTHER rooms
    exclusives = _other_room_exclusives(bible, cur_loc, place_allowed_blob)
    nar_lower = narration.lower()
    wrong_landmarks = []
    for phrase, owner in exclusives.items():
        if re.search(rf"\b{re.escape(phrase)}\b", nar_lower):
            wrong_landmarks.append(f"{phrase} (belongs to {owner})")
    if wrong_landmarks:
        p.append("wrong-room landmark mentioned: " + ", ".join(wrong_landmarks[:2]))

    # Reject re-unlocking an obstacle already opened on an earlier page
    if nodes is not None:
        hist = branch_history(nodes, node)
        earlier_opened = set(hist.get("opened_obstacles", set()))
        if earlier_opened & {"door", "gate", "chest", "box", "safe", "hatch", "trapdoor"}:
            earlier_opened.add("lock")
        if earlier_opened and not PROSE_REUNLOCK_RE.search(f"{node.get('via', '')} {beat_ev}"):
            reunlocked = []
            for sent in _split_sentences(narration):
                if PROSE_REUNLOCK_RE.search(sent):
                    sl = sent.lower()
                    for obs in earlier_opened:
                        if re.search(rf"\b{obs}s?\b", sl) and obs not in reunlocked:
                            reunlocked.append(obs)
            if reunlocked:
                p.append(
                    "re-unlocks obstacle already opened earlier (do not unlock it again): "
                    + ", ".join(reunlocked)
                )

    # Live-page physical continuity against upcoming choices
    if node["role"] == "live" and node.get("choices"):
        beat_opened = extract_opened_obstacles(beat_ev)
        prose_opened = set(extract_opened_obstacles(narration))
        for sent in _split_sentences(narration):
            if PROSE_WIDE_OPEN_RE.search(sent):
                sl = sent.lower()
                for obs in OBSTACLE_NOUNS:
                    if re.search(rf"\b{obs}s?\b", sl):
                        prose_opened.add(obs)
        premature_open = []
        for ch in node["choices"]:
            lbl = ch.get("label", "")
            if REOPEN_VERB_RE.search(lbl):
                ll = lbl.lower()
                for obs in prose_opened - beat_opened:
                    if re.search(rf"\b{obs}s?\b", ll) and obs not in premature_open:
                        premature_open.append(obs)
        if premature_open:
            p.append(
                "prematurely opens obstacle needed by upcoming choice (keep it closed/jammed): "
                + ", ".join(premature_open)
            )

        # Reject slamming/sealing a door shut if an upcoming choice passes through it
        if not PROSE_SHUT_BEHIND_RE.search(beat_ev):
            closed_obs = set()
            for sent in _split_sentences(narration):
                if PROSE_SHUT_BEHIND_RE.search(sent):
                    sl = sent.lower()
                    for obs in OBSTACLE_NOUNS:
                        if re.search(rf"\b{obs}s?\b", sl):
                            closed_obs.add(obs)
            blocked_pass = []
            for ch in node["choices"]:
                lbl = ch.get("label", "")
                if MOVE_VERB_RE.search(lbl):
                    ll = lbl.lower()
                    for obs in closed_obs:
                        if re.search(rf"\b{obs}s?\b", ll) and obs not in blocked_pass:
                            blocked_pass.append(obs)
            if blocked_pass:
                p.append(
                    "slams or seals passage needed by upcoming choice (keep it passable): "
                    + ", ".join(blocked_pass)
                )

        # Reject prematurely dropping/destroying/depleting a held item
        held_now = set(node.get("inventory", [])) | set(bt.get("gains", []))
        premature_lost = []
        for item in held_now:
            if PREMATURE_LOSS_RE.search(beat_ev) and text_mentions_object(beat_ev, item, unique_heads):
                continue
            for sent in _split_sentences(narration):
                if text_mentions_object(sent, item, unique_heads) and PREMATURE_LOSS_RE.search(sent):
                    if item not in premature_lost:
                        premature_lost.append(item)
        if premature_lost:
            p.append(
                "prematurely drops, ruins, or depletes held item (keep it intact in hand): "
                + ", ".join(premature_lost)
            )

        # Visually signpost any unvisited destination room explicitly named in upcoming choices
        unintroduced_dests = []
        text_lower = text.lower()
        for pname in _upcoming_destination_places(bible, node, nodes):
            pn = norm(pname)
            if pn and not re.search(rf"\b{re.escape(pn)}\b", text_lower):
                unintroduced_dests.append(pname)
        if unintroduced_dests:
            p.append(
                "unintroduced destination name in upcoming choices (briefly signpost via a plaque, sign, label, "
                "or NPC cue without describing its interior): "
                + ", ".join(unintroduced_dests)
            )

        # Every concrete target/action in upcoming choices must be visibly introduced & motivated in prose
        ungrounded_ch = _ungrounded_choice_nouns(node.get("choices", []), text, bible=bible)
        if ungrounded_ch:
            desc = "; ".join(f"'{noun}' in \"{lbl}\"" for noun, lbl in ungrounded_ch[:2])
            p.append(
                f"unmotivated choice element not shown in scene ({desc} — "
                f"visibly introduce the physical object and reason to consider it without summarizing the choice)"
            )

    # First-appearance NPC check: any character NOT seen earlier on this branch must be explicitly introduced arriving/emerging
    if nodes is not None and bt.get("characters"):
        seen_before = set(branch_history(nodes, node).get("seen_chars", set()))
        sudden_chars = []
        all_sents = _split_sentences(text)
        for ch in bt.get("characters", []):
            if ch in seen_before:
                continue
            first_sent = next((s for s in all_sents if _mentions_character(s, ch)), "")
            if first_sent and not CHAR_INTRO_RE.search(first_sent):
                sudden_chars.append(ch)
        if sudden_chars:
            p.append(
                "unintroduced character acts as if already beside you (first appearance on this branch — "
                "explicitly show them emerging, stepping out, or arriving in their first sentence): "
                + ", ".join(sudden_chars)
            )

    # Ending closure check: bad/final endings MUST deliver a complete, settled final fate (no open cliffhangers)
    if node["role"] in ("bad", "final") and paragraphs:
        last_para = paragraphs[-1]
        closing_window = " ".join(paragraphs[-2:])
        if ENDING_CLIFFHANGER_RE.search(last_para):
            p.append(
                "ending cuts off on a cliffhanger instead of a closed epilogue "
                "(do NOT end by opening a door/trapdoor or descending into darkness — state the final lasting fate)"
            )
        fate_re = ENDING_BAD_FATE_RE if node["role"] == "bad" else ENDING_FINAL_FATE_RE
        if not fate_re.search(closing_window):
            p.append(
                "ending lacks an explicit final fate/epilogue "
                "(clearly state whether you triumph/break the curse/return free, die, are captured, or leave empty-handed)"
            )

    return p


def _prose_problem_score(problems):
    score = 0
    for prob in problems:
        if any(k in prob for k in (
            "unplanned item", "wrong room", "wrong-room landmark",
            "prematurely opens", "prematurely drops", "slams or seals",
            "re-unlocks", "missing character", "missing picked-up",
            "already holds unheld item", "treats newly gained item",
            "opening paragraph ignores", "new room transition missing",
            "mute character speaks", "unintroduced character acts as if",
        )):
            score += 5
        elif any(k in prob for k in (
            "ending cuts off on a cliffhanger", "ending lacks an explicit final fate",
        )):
            score += 4
        elif any(k in prob for k in (
            "summarizes upcoming choices", "meta-commentary", "second person",
            "too short for monetization", "too long for Reels/Shorts",
            "unmotivated choice element",
        )):
            score += 3
        elif "unintroduced destination name" in prob:
            score += 2
        else:
            score += 1
    return score


def _scene_context(bible, node, nodes):
    bt = node["beat"]
    place_map = {pl["name"]: pl for pl in bible["places"]}
    char_map = {c["name"]: c for c in bible["characters"]}
    obj_map = {o["name"]: o for o in bible["objects"]}

    cur_loc = bt["location"]
    pl = place_map.get(cur_loc)
    if pl:
        conn = pl.get("connection", "").strip()
        suffix = f" (passage onward: {conn})" if conn else ""
        place_line = f"{pl['name']} — {pl['description']}{suffix}"
    else:
        place_line = cur_loc

    # Explicit entry passage so model never invents wrong-room doors when entering
    pid = node.get("parent")
    parent_loc = ""
    if pid and pid in nodes and nodes[pid].get("beat"):
        parent_loc = nodes[pid]["beat"].get("location", "")
    if not parent_loc:
        entry_line = f"Opening scene in {cur_loc}."
    elif norm(parent_loc) == norm(cur_loc):
        entry_line = f"Still inside {cur_loc} (no room change)."
    else:
        ppl = place_map.get(parent_loc, {})
        pconn = ppl.get("connection", "").strip()
        via_txt = f" via {pconn}" if pconn else ""
        entry_line = f"Just moved from {parent_loc} into {cur_loc}{via_txt}. Use ONLY this transition."

    hist = branch_history(nodes, node)
    opened_earlier = sorted(hist.get("opened_obstacles", set()))
    opened_line = ", ".join(opened_earlier) if opened_earlier else "none"

    next_places = _upcoming_destination_places(bible, node, nodes)
    if next_places:
        cur_conn = (pl.get("connection", "").strip() if pl else "")
        conn_hint = f" (via {cur_conn})" if cur_conn else ""
        next_places_line = ", ".join(next_places) + conn_hint
    else:
        next_places_line = "none"

    seen_chars = set(hist.get("seen_chars", set()))
    chars = bt.get("characters", [])
    if chars:
        c_parts = []
        for name in chars:
            c = char_map.get(name)
            first_tag = " [FIRST APPEARANCE — explicitly show them arriving/emerging before they act!]" if name not in seen_chars else " [already met]"
            if c:
                c_parts.append(f"{c['name']}{first_tag} ({c['role']}; wants: {c['wants']})")
            else:
                c_parts.append(f"{name}{first_tag}")
        characters_line = "; ".join(c_parts)
    else:
        characters_line = "None (you are alone)."

    def fmt_objs(names):
        if not names:
            return "none"
        parts = []
        for name in names:
            o = obj_map.get(name)
            parts.append(f"{name} ({o['function']})" if o else name)
        return "; ".join(parts)

    inventory_line = fmt_objs(node.get("inventory", []))
    objects_line = fmt_objs(bt.get("objects", []))
    gains = bt.get("gains", [])
    gains_line = f"\nPicked up on this page: {', '.join(gains)}" if gains else ""

    visual_ctx = {
        "location": cur_loc,
        "location_description": pl["description"] if pl else "",
        "connection": (pl.get("connection", "") if pl else ""),
        "entry": entry_line,
        "next_places": list(next_places),
        "characters": chars,
        "inventory": list(node.get("inventory", [])),
        "objects": list(bt.get("objects", [])),
        "gains": list(gains),
        "tone": bible.get("tone", ""),
    }
    return (
        place_line, entry_line, opened_line, next_places_line,
        characters_line, inventory_line, objects_line, gains_line, visual_ctx,
    )


def _task_block(node, story_slots, vcfg):
    _, tgt_lo_w, tgt_hi_w, _, _ = _word_budget(node["role"], vcfg)
    tgt = vcfg.get("target_duration_sec", [68, 84])
    tgt_lo_s, tgt_hi_s = int(tgt[0]), int(tgt[1])
    per_beat_lo = max(16, tgt_lo_w // max(1, story_slots) - 2)
    per_beat_hi = max(per_beat_lo + 6, tgt_hi_w // max(1, story_slots) + 3)
    roles = _beat_roles(node["role"], story_slots)

    live_guides = {
        "hook": "immediate visual action/consequence of the reader's choice (and explicit entry if moving to a new room).",
        "orientation": "vivid spatial grounding of the current room — lighting, textures, sound, and immediate layout.",
        "discovery": "concrete visual detail, clue, item pickup, or character entrance.",
        "interaction": "physical inspection, tense exchange, or testing an object/mechanism.",
        "escalation": "rising pressure, subtle shift, warning sign, or approaching threat.",
        "complication": "sudden block, dilemma, or sharp revelation that tightens the stakes.",
        "cliffhanger": "pure frozen visual tension setting up ONLY the two upcoming choices below.",
    }
    end_guides = {
        "hook": "immediate visual action/consequence of the reader's final choice.",
        "approach": "committing physically to the path — concrete movement, sound, and environment.",
        "discovery": "pivotal detail, reveal, or reaction from an object or character.",
        "turning_point": "the decisive shift where the outcome becomes unavoidable.",
        "escalation": "peak physical stakes and sensory tension.",
        "climax": "the unmistakable decisive moment of victory, revelation, or doom.",
        "resolution": "final lingering image delivering the definitive ending cleanly (no open cliffhanger, no choices).",
    }
    guides = live_guides if node["role"] == "live" else end_guides
    beat_lines = "\n".join(
        f"- Paragraph {i + 1} ({r.replace('_', ' ').title()}): {guides.get(r, 'concrete visual progression and sensory detail.')}"
        for i, r in enumerate(roles)
    )

    if node["role"] == "live":
        ch_lines = "\n".join(f'- "{c["label"]}"' for c in node.get("choices", []))
        return (
            f"Write EXACTLY {story_slots} brief, punchy visual beats (1-2 short sentences each, ~{per_beat_lo}-{per_beat_hi} words per beat, "
            f"**STRICTLY {tgt_lo_w}-{tgt_hi_w} words total** — never exceed {tgt_hi_w} words so the Short stays under 88s), separated by blank lines:\n"
            f"{beat_lines}\n"
            f"Upcoming choices (do NOT perform, summarize, or name them in prose, and do NOT suggest a third option):\n{ch_lines}"
        )
    end_kind = "early fatal/failure" if node["role"] == "bad" else "final story"
    return (
        f"This is an {end_kind} ENDING Short. Write EXACTLY {story_slots} brief, punchy visual beats "
        f"(1-2 short sentences each, ~{per_beat_lo}-{per_beat_hi} words per beat, "
        f"**STRICTLY {tgt_lo_w}-{tgt_hi_w} words total** — never exceed {tgt_hi_w} words so the Short stays under 88s), separated by blank lines:\n"
        f"{beat_lines}\n"
        f"CLOSED EPILOGUE RULE: Deliver the COMPLETE, unmistakable final outcome and lasting fate "
        f"(for a good ending: goal achieved, curse broken, safe escape/return home; for a bad ending: death, captivity, or defeated empty-handed return). "
        f"NEVER end by merely opening a door/trapdoor or descending into a passage (no open cliffhanger, no choices)."
    )


def write_page(cfg, story, node):
    bible = story["bible"]
    nodes = story["nodes"]
    vcfg = video_spec(cfg)
    ctx_limit = cfg["story"].get("context_pages", 6)
    n_frames = cfg.get("images", {}).get("frames_per_node", 8)
    story_slots = max(2, int(n_frames) - 1)
    tgt = vcfg.get("target_duration_sec", [68, 84])
    pacing_line = (
        f"Write vivid, punchy narration designed as a voiceover script for a {int(tgt[0])}-{int(tgt[1])} second "
        f"vertical 9:16 Short video (1 page = 1 full monetizable episode: {story_slots} visual beats + final choice/ending card)."
    )

    pid = node.get("parent")
    prev_text = nodes[pid].get("text", "") if pid and pid in nodes else ""

    (
        place_line, entry_line, opened_line, next_places_line,
        chars_line, inv_line, objs_line, gains_line, visual_ctx,
    ) = _scene_context(bible, node, nodes)
    via_line = (
        f'The reader chose: "{node["via"]}". Open paragraph 1 immediately with this exact action and its direct result.'
        if node.get("via")
        else "Opening Short: establish the place and immediate hook in paragraph 1."
    )

    protagonist_line = (
        bible.get("protagonist", "").strip()
        or f"Follow the protagonist's identity, defining limitation/weakness, and goal from: {story['premise']}"
    )
    system = load_prompt(cfg, "system.md")
    base_user = render(
        load_prompt(cfg, "prose_page.md"),
        premise=story["premise"],
        tone=bible.get("tone") or "restrained, concrete, and atmospheric",
        pacing_line=pacing_line,
        protagonist_line=protagonist_line,
        setting=bible.get("setting", ""),
        place_line=place_line,
        entry_line=entry_line,
        opened_line=opened_line,
        next_places_line=next_places_line,
        characters_line=chars_line,
        inventory_line=inv_line,
        objects_line=objs_line,
        gains_line=gains_line,
        chain=chain_for(nodes, node["id"], limit=ctx_limit) or "This is the first page.",
        previous_page=prev_tail(prev_text) or "None. This is the opening page.",
        via_line=via_line,
        beat_event=node["beat"]["event"],
        task_block=_task_block(node, story_slots, vcfg),
    )

    best_text, best_paras, best_p, best_score = None, None, None, 10**9
    last_problems = []
    retries = cfg["story"].get("max_retries", 3)
    num_predict = min(cfg.get("options", {}).get("num_predict", 750), 700)

    for attempt in range(retries):
        user = base_user
        if last_problems:
            user += "\n\nFIX FROM PREVIOUS ATTEMPT: " + "; ".join(last_problems) + "."
        try:
            raw = chat_text(
                cfg, system, user,
                num_predict=num_predict,
                temp_bump=0.08 * attempt,
                think=cfg.get("think", False),
            )
        except Exception as e:
            print(f"  attempt {attempt + 1}: error {e}", flush=True)
            continue
        text, paras = normalize_prose(raw)
        problems = prose_problems(text, paras, node, prev_text, bible, nodes=nodes, entry_line=entry_line, cfg=cfg)
        sc = _prose_problem_score(problems)
        if best_p is None or sc < best_score:
            best_text, best_paras, best_p, best_score = text, paras, problems, sc
        if not problems:
            break
        last_problems = problems
        print(f"  attempt {attempt + 1}: {', '.join(problems)}, retrying", flush=True)

    if best_text is None:
        raise RuntimeError("model returned no valid answer")

    frames = split_frames(best_paras, node, n_frames=n_frames, vcfg=vcfg)
    node["text"] = best_text
    node["paragraphs"] = best_paras
    node["frames"] = frames
    node["estimated_duration_sec"] = round(frames[-1]["end_sec"], 1) if frames else 0.0
    node["visual_context"] = visual_ctx
    node["prose_review"] = list(best_p)
    attach_baseline_storyboard(node, bible, cfg, vcfg)


def export_md(cfg, story):
    vcfg = video_spec(cfg)
    story["video_spec"] = vcfg
    story["frames_per_node"] = cfg.get("images", {}).get("frames_per_node", story.get("frames_per_node", 8))
    save_storyboard(cfg, story, vcfg)

    res = vcfg.get("resolution", [1080, 1920])
    min_d = int(vcfg.get("min_duration_sec", 62))
    max_d = int(vcfg.get("max_duration_sec", 88))
    lines = [f"# {story['premise']}\n"]
    shorts = [
        f"# Shorts Scripts: {story['premise']}",
        f"_Master spec: {vcfg.get('aspect_ratio', '9:16')} ({res[0]}x{res[1]} @ {vcfg.get('fps', 30)}fps, "
        f"{vcfg.get('video_codec', 'libx264')}/{vcfg.get('audio_codec', 'aac')}, {vcfg.get('audio_lufs', -14.0)} LUFS) | "
        f"Monetization window: {min_d}–{max_d}s_\n",
    ]

    for n in story["nodes"].values():
        if not n.get("text"):
            continue
        loc = n["beat"]["location"] if n.get("beat") else ""
        tag = {"live": "", "bad": " [BAD END]", "final": " [FINAL END]"}.get(n["role"], "")
        lines.append(f"## Page {n['id']} (depth {n['depth']} — {loc}){tag}\n")
        lines.append(n["text"] + "\n")
        if n["role"] != "live":
            lines.append("**THE END**\n")
        else:
            for c in n.get("choices", []):
                lines.append(f"- {c['label']} -> page {c['target']}")
            lines.append("")

        dur = round(float(n.get("estimated_duration_sec") or (n["frames"][-1].get("end_sec", 0) if n.get("frames") else 0)), 1)
        monet_badge = "OK" if min_d <= dur <= max_d else "CHECK_LEN"
        vctx = n.get("visual_context", {})
        chars = ", ".join(vctx.get("characters", [])) or "alone"
        inv = ", ".join(vctx.get("inventory", [])) or "none"
        i2v_idx = [
            str(fr["index"]) for fr in n.get("frames", [])
            if fr.get("storyboard", {}).get("visual", {}).get("animation_mode") == "i2v"
        ]
        i2v_txt = f" | I2V frames: #{', #'.join(i2v_idx)}" if i2v_idx else ""
        shorts.append(f"## Short {n['id']} (~{dur:.0f}s [{monet_badge}] | depth {n['depth']} — {loc}){tag}")
        shorts.append(f"_Cast: {chars} | Inventory: {inv}{i2v_txt}_\n")
        for fr in n.get("frames", []):
            ts = f"[{_fmt_ts(fr.get('start_sec', 0))}–{_fmt_ts(fr.get('end_sec', 0))}]"
            role_lbl = fr.get("beat_role", fr["kind"]).upper()
            sb = fr.get("storyboard") or {}
            vis = sb.get("visual") or {}
            aud = sb.get("audio") or {}
            mode_tag = (vis.get("animation_mode") or "").upper()
            mode_suffix = f" | {mode_tag}" if mode_tag else ""
            if fr["kind"] == "story":
                shorts.append(f"**{ts} Frame {fr['index']} ({role_lbl}{mode_suffix}):** {fr['text']}")
                if vis.get("shot_type") or aud.get("sfx"):
                    sfx_str = ", ".join(aud.get("sfx") or [])
                    shorts.append(
                        f"  - _Audio:_ SFX: {sfx_str or 'none'} | Mood: {aud.get('music_mood', '')}"
                    )
                    shorts.append(
                        f"  - _Visual:_ {vis.get('shot_type', '')} ({vis.get('camera_move', '')})"
                    )
                shorts.append("")
            elif fr["kind"] == "choice":
                shorts.append(f"**{ts} Frame {fr['index']} (CHOICE CARD):**")
                for idx, ch in enumerate(n.get("choices", []), 1):
                    shorts.append(f"  {idx}. {ch['label']} -> Short {ch['target']}")
                shorts.append("")
            else:
                end_lbl = "BAD ENDING" if fr.get("role") == "bad" else "FINAL ENDING"
                shorts.append(f"**{ts} Frame {fr['index']} ({end_lbl} CARD):** **THE END**\n")

    out_dir = cfg["paths"]["out_dir"]
    with open(os.path.join(out_dir, "story.md"), "w", encoding="utf-8") as f:
        f.write("\n".join(lines).rstrip() + "\n")
    with open(os.path.join(out_dir, "shorts_script.md"), "w", encoding="utf-8") as f:
        f.write("\n".join(shorts).rstrip() + "\n")


def init_or_load_story(cfg, plan_file):
    if not os.path.exists(plan_file):
        sys.exit(f"Plan file not found: {plan_file}. Run: uv run python src/make_plan.py ...")
    with open(plan_file, encoding="utf-8") as f:
        plan = json.load(f)
    if not plan.get("nodes") or any(n.get("beat") is None for n in plan["nodes"].values()):
        sys.exit("Plan is incomplete (missing beats). Finish planning first with src/make_plan.py")

    sp = story_path(cfg)
    if os.path.exists(sp):
        with open(sp, encoding="utf-8") as f:
            story = json.load(f)
        if story.get("premise") == plan.get("premise") and set(story.get("nodes", {})) == set(plan["nodes"]):
            log(cfg, 1, "Resuming existing story")
            return story

    story = {
        "premise": plan["premise"],
        "bible": plan["bible"],
        "frames_per_node": cfg.get("images", {}).get("frames_per_node", 8),
        "video_spec": video_spec(cfg),
        "nodes": {},
    }
    for nid, n in plan["nodes"].items():
        story["nodes"][nid] = {
            **n,
            "text": "",
            "paragraphs": [],
            "frames": [],
            "estimated_duration_sec": 0,
            "visual_context": {},
            "prose_review": [],
        }
    save(cfg, story)
    return story


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--config")
    ap.add_argument("--story", help="Path to story YAML/JSON file (e.g. stories/akrum.yaml)")
    ap.add_argument("--out-name", help="Story folder name under out/ (e.g. akrum)")
    ap.add_argument("--version", help="Specific version folder (e.g. v1 or 1; default: latest)")
    ap.add_argument("--plan", help="Explicit path to plan.json (outputs story.json/md alongside it)")
    ap.add_argument("--style-file", help="Path to modular visual style YAML/JSON (e.g. styles/dark_cyberpunk_pixel.yaml)")
    ap.add_argument("--limit", type=int, default=0, help="Generate at most N pending pages")
    ap.add_argument("--node", nargs="+", help="Generate (or regenerate) specific node id(s), e.g. n001 n002")
    ap.add_argument("--force", action="store_true", help="Regenerate already written pages")
    args = ap.parse_args()

    cfg = load_config(args.config)
    style_name = apply_style_file(cfg, style_file=args.style_file, story_file=args.story)
    if style_name:
        log(cfg, 1, f"Using style preset: {style_name}")
    pfile, out_dir = resolve_story_output(
        cfg,
        story_file=args.story,
        out_name=args.out_name,
        version=args.version,
        plan_override=args.plan,
    )
    cfg["paths"]["out_dir"] = out_dir
    log(cfg, 1, f"Using plan: {pfile}")
    story = init_or_load_story(cfg, pfile)

    if args.node:
        unknown = [nid for nid in args.node if nid not in story["nodes"]]
        if unknown:
            sys.exit(f"Unknown node id(s): {', '.join(unknown)}")
        todo = [story["nodes"][nid] for nid in args.node]
    elif args.force:
        todo = list(story["nodes"].values())
    else:
        todo = [n for n in story["nodes"].values() if not n.get("text")]

    if args.limit and args.limit > 0:
        todo = todo[:args.limit]

    if not todo:
        export_md(cfg, story)
        log(cfg, 1, f"All pages already written: {os.path.join(out_dir, 'story.json')}, story.md, shorts_script.md, storyboard.json")
        return

    total = len(story["nodes"])
    already = sum(1 for n in story["nodes"].values() if n.get("text") and n not in todo)
    for idx, node in enumerate(todo, start=already + 1):
        log(cfg, 1, f"[{idx}/{total}] {node['id']} {node['role']}, depth {node['depth']}")
        t = time.time()
        write_page(cfg, story, node)
        save(cfg, story)
        log(cfg, 2, "\n" + node["text"] + "\n")
        log(cfg, 1, f"  done in {time.time() - t:.0f} s")

    export_md(cfg, story)
    review = [n["id"] for n in story["nodes"].values() if n.get("prose_review")]
    log(cfg, 1, f"Done: {os.path.join(out_dir, 'story.json')}, story.md, shorts_script.md, storyboard.json")
    if review:
        log(cfg, 1, "Pages with prose review flags: " + ", ".join(review))


if __name__ == "__main__":
    main()
