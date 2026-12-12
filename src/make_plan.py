import argparse
import copy
import json
import os
import random
import re
import sys
import time
from collections import Counter

from pydantic import BaseModel, Field

from prompt_utils import load_prompt, render
from llm import load_config, chat_json, chat_text
from story_paths import apply_style_file, resolve_plan_output

NOT_CHARACTERS = {"reader", "you", "player", "protagonist"}
BANNED_OBJECTS = {
    "door", "room", "pocket", "cellar", "house", "wall", "floor", "window",
    "safe", "vault", "cabinet", "shelf", "shelves", "table", "chair", "bed",
    "statue", "grate", "hatch", "stairs", "staircase", "corridor", "tunnel",
    "bridge", "pillar", "altar", "coffin", "crate", "crates",
}
GENERIC_NOUNS = {
    "note", "page", "book", "mark", "sign", "part", "door", "room", "wall",
    "hand", "line", "side", "piece", "thing", "item", "object",
}
CHAR_TITLES = {
    "the", "a", "an", "mr", "mrs", "ms", "dr", "sir", "lord", "lady",
    "aunt", "uncle", "captain", "detective", "inspector", "professor",
    "doctor", "officer", "constable", "father", "mother", "brother", "sister",
}
BANNED_PLACE_ENDINGS = {"door", "lock", "key"}
SEARCH_ONLY_RE = re.compile(
    r"\b(?:find|search\s+(?:for|the)|look\s+for|dig\s+(?:for|up|near)|uncover|locate|hunt\s+for)\b",
    re.I,
)
USE_ITEM_RE = re.compile(
    r"\b(?:use|using|feed|give|hand|offer|unlock|open|burn|pour|throw|flash|shine|"
    r"swing|cut|pry|write|smear|smash|drop|wedge|insert|turn|press)\b",
    re.I,
)
STOP_STEMS = {
    "reade", "their", "there", "where", "which", "about", "after", "again",
    "could", "would", "should", "while", "throu", "befor", "under", "other",
    "still", "never", "first", "take", "takes", "make", "makes", "find", "finds",
    "tries", "move", "moves", "turn", "turns", "keep", "keeps", "give", "gives",
    "lead", "leads", "using", "being", "until", "inste", "witho",
}
PASSAGE_RE = re.compile(
    r"\b("
    r"stairs?|staircase|stairway|steps?|doorway|archway|gate|hatch|trapdoor|"
    r"tunnel|passage|passageway|corridor|hallway|ladder|shaft|walkway|catwalk|"
    r"path|trail|bridge|road|alley|airlock|elevator|lift|portal|ramp|dock|exit|ferry|"
    r"(?:cellar|iron|locked|heavy|wooden|secret|steel|blast|side|back|front)\s+door|"
    r"descend(?:s|ing)?|ascend(?:s|ing)?|climb(?:s|ing)?|enter(?:s|ing)?|"
    r"cross(?:es|ing)?|crawl(?:s|ing)?|"
    r"(?:go|head|step|walk|move|slip|drop|venture|pass|push|lead(?:s|ing)?)\s+"
    r"(?:down|up|into|through|toward|towards|to\s+the|onto|across)"
    r")\b",
    re.I,
)
CONN_SPLIT_RE = re.compile(
    r"\s*[;,.]\s*(?:connects?(?:\s+to(?:\s+the)?\s+next(?:\s+place)?)?\s+(?:via|through|by|to)|"
    r"passage(?:\s+to\s+next)?\s*:|"
    r"leads?\s+(?:to|down|up|into|through))\s+(.+)$",
    re.I,
)
OBSTACLE_NOUNS = (
    "door", "grate", "hatch", "trapdoor", "gate", "chest", "box", "crate",
    "lock", "latch", "pedestal", "seal", "chain", "chains", "wall", "slab",
    "bookshelf", "barrier", "bars", "mirror", "vent", "window", "panel",
    "safe", "cabinet", "drawer", "airlock", "portal",
)
CHOICE_GROUNDING_GROUPS = (
    ("symbol", "symbols", "rune", "runes", "sigil", "sigils", "glyph", "glyphs", "inscription", "inscriptions", "marking", "markings", "carving", "carvings", "etch", "etched"),
    ("stairwell", "stairs", "staircase", "stairway", "steps"),
    ("ladder", "rungs"),
    ("bridge", "walkway", "catwalk"),
    ("trapdoor", "hatch"),
    ("grate", "vent", "shaft"),
    ("lever", "switch", "button", "keypad", "console", "terminal", "panel"),
    ("statue", "statues", "sculpture"),
    ("altar", "pedestal", "shrine"),
    ("chain", "chains", "link", "links"),
    ("rope", "cord", "cable", "wire", "wires"),
    ("lock", "keyhole", "latch", "bolt", "padlock"),
    ("key", "keys"),
    ("mirror", "mirrors", "reflection"),
    ("door", "doors", "doorway", "gate", "gates", "archway"),
    ("corridor", "hallway", "passage", "passageway", "tunnel"),
    ("chest", "crate", "box", "safe", "cabinet", "drawer"),
    ("plaque", "sign", "label", "notice"),
    ("bench", "table", "desk", "bookshelf", "shelves"),
    ("well", "pit", "hole", "chasm", "crevice", "crack"),
)
CHOICE_GROUNDING_MAP = {word: grp for grp in CHOICE_GROUNDING_GROUPS for word in grp}


def _ungrounded_choice_nouns(choices, scene_text, bible=None, extra_allowed_text=""):
    """Return list of (noun, choice_label) for concrete physical targets/actions in choices
    that are never visibly introduced or motivated in scene_text."""
    if not choices:
        return []
    sl = f"{scene_text or ''} {extra_allowed_text or ''}".lower()
    place_words = set()
    for pl in (bible or {}).get("places", []):
        for w in re.findall(r"[a-z]+", pl.get("name", "").lower()):
            if len(w) >= 3:
                place_words.add(w)
    obj_names = [o.get("name", "") for o in (bible or {}).get("objects", []) if o.get("name")]
    out = []
    for raw in choices:
        lbl = raw.get("label", "") if isinstance(raw, dict) else str(raw or "")
        lbl_l = lbl.lower()
        # Strip named bible objects from choice before checking nouns (object presence is validated separately)
        check_l = lbl_l
        for oname in obj_names:
            on = norm(oname)
            if on and on in check_l:
                check_l = re.sub(rf"\b{re.escape(on)}\b", " ", check_l)
        check_l = re.sub(r"\bas\s+a\s+key\b", " ", check_l)
        tokens = re.findall(r"[a-z]+", check_l)
        for tok in tokens:
            if tok not in CHOICE_GROUNDING_MAP:
                continue
            # Don't double-flag words that are purely part of a bible place name (e.g. 'gate' in 'The Ruined Gate')
            if tok in place_words and any(
                re.search(rf"\b{re.escape(norm(pl['name']))}\b", lbl_l)
                for pl in (bible or {}).get("places", [])
                if tok in pl.get("name", "").lower()
            ):
                continue
            grp = CHOICE_GROUNDING_MAP[tok]
            if not any(re.search(rf"\b{re.escape(alt)}\b", sl) for alt in grp):
                out.append((tok, lbl))
                break
    return out
RESOLVED_OPEN_RE = re.compile(
    r"\b(?:swings?\s+(?:open|inward|outward|wide)|creaks?\s+open|flies?\s+open|"
    r"clicks?\s+open|slides?\s+(?:open|back)|opens?\b|opened\b|yields?\b|unlocks?\b|unlocked\b|"
    r"breaks?\s+(?:open|through)|broken\s+(?:open|through)|forced?\s+open|"
    r"smashes?\s+(?:open|through)|smashed\s+(?:open|through)|"
    r"shatters?\b|shattered\b|crumbles?\b|crumbled\b|collapses?\b|collapsed\b|"
    r"snaps?\s+(?:open|off|in\s+two)|cracks?\s+open|falls?\s+open|gives?\s+way|"
    r"torn\s+open|pried\s+open|pushed\s+open|pops?\s+open|revealing\b|reveals?\b)",
    re.I,
)
PARTIAL_BLOCK_RE = re.compile(
    r"\b(?:only\s+a\s+few\s+inches|only\s+slightly|a\s+crack|jammed|jamming|"
    r"resists?|does\s+not\s+budge|won't\s+budge|immovable|fails?\s+to|"
    r"tried\s+to|trying\s+to|attempt(?:s|ed|ing)?\s+to|"
    r"without\s+opening|remains?\s+(?:locked|shut|closed|sealed))\b",
    re.I,
)
REOPEN_VERB_RE = re.compile(
    r"\b(?:open|push|force|pry|unlock|kick|shove|pull|break|smash|shatter|turn|twist)\b",
    re.I,
)
ACQUIRE_VERB_RE = re.compile(
    r"\b(?:take|grab|pick\s+up|reach\s+for|search\s+(?:for|the)|find|"
    r"look\s+for|reveal|collect|retrieve|snatch)\b",
    re.I,
)
CHAR_TAKE_VERB_RE = re.compile(
    r"\b(?:grabs?|snatches?|steals?|takes?|holds?|holding|keeps?|clutches?|pockets?|seizes?)\b",
    re.I,
)
MOVE_VERB_RE = re.compile(
    r"\b(?:descend(?:s|ing)?|ascend(?:s|ing)?|climb(?:s|ing)?|enter(?:s|ing)?|"
    r"cross(?:es|ing)?|crawl(?:s|ing)?|go|head|step|walk|move|slip|drop|venture|"
    r"pass|push\s+past|run|rush|follow|advance|squeeze)\b",
    re.I,
)
LIVE_FATAL_RE = re.compile(
    r"\b(?:"
    r"(?:kills?|slays?|murders?|stabs?|crushes?|impales?|strangles?|shoots?|beheads?)\s+you(?:\s+(?:dead|instantly))?|"
    r"strikes?\s+you\s+down(?:\s+instantly)?|"
    r"you\s+(?:die|are\s+(?:killed|dead|slain|crushed\s+to\s+death|trapped\s+forever|sealed\s+(?:inside|in)\s+forever))|"
    r"ends?\s+your\s+life|seals?\s+your\s+fate\s+forever"
    r")\b",
    re.I,
)
READER_PICKUP_RE = re.compile(
    r"\byou\b[^,.;!?]{0,45}\b(?:pick\s+up|grab|take|pocket|claim|retrieve|collect|seize|snatch|tuck|slip)\b",
    re.I,
)
READER_USE_OBJ_RE = re.compile(
    r"\b(?:you|reader)\b[^,.;!?]{0,35}\b(?:draw|draws|swing|swings|wield|wields|use|uses|stab|stabs|"
    r"attack|attacks|strike|strikes|fight|fights|unlock|unlocks|open|opens|flash|flashes|"
    r"shine|shines|pour|pours|burn|burns|hand|hands|offer|offers|throw|throws|thrust|thrusts|"
    r"insert|inserts|press|presses|turn|turns|pull\s+out|pulls\s+out|raise|raises)\b",
    re.I,
)
OUTCOME_SYNONYM_GROUPS = (
    {"kill", "kills", "die", "dies", "dead", "death", "slay", "slain", "strik", "crush", "fatal", "bleed", "peris", "murd"},
    {"trap", "traps", "seal", "seals", "lock", "locks", "bury", "burie", "entom", "stuck", "caged"},
    {"escap", "flee", "flees", "fled", "exit", "surfa", "free", "frees", "freed"},
    {"stone", "petri", "harde", "statu"},
)
PREMISE_ROLE_RE = re.compile(r"\byou\s+are\s+(?:(?:a|an|the)\s+)?([^,.;:!?]+)", re.I)


# ---------- schemas ----------
class Place(BaseModel):
    name: str = Field(description="Short place name, e.g. 'Wine Cellar'")
    description: str = Field(description="One short sentence: what is here")
    connection: str = Field(
        default="",
        description="Physical passage to the next place, e.g. 'iron stairs down to the Crypt'; "
                    "empty string for the deepest place",
    )


class Character(BaseModel):
    name: str = Field(description="Short name, 1-2 words")
    role: str = Field(description="Who they are, max 8 words")
    appearance: str = Field(
        default="",
        description="Concrete visual appearance for video generation (silhouette, outfit, colors, signature detail matching the visual style)",
    )
    knows: str = Field(description="Secret or fact they know, 1 sentence")
    wants: str = Field(description="What they want from the reader, 1 sentence")


class StoryObject(BaseModel):
    name: str = Field(description="Short portable item name, e.g. 'brass key'")
    found_in: str = Field(
        default="",
        description="Exact place name from places where this item is initially located",
    )
    function: str = Field(description="What it does or reveals, 1 sentence")


class Bible(BaseModel):
    protagonist: str = Field(
        default="",
        description="Who 'you' are from the premise: defining trait, physical/personal limitation or weakness, and central goal (1-2 sentences)",
    )
    protagonist_appearance: str = Field(
        default="",
        description="Concrete visual appearance of the protagonist for video generation (silhouette, outfit, signature colors & detail matching the visual style)",
    )
    setting: str = Field(description="Where and when the story takes place, 1-2 sentences")
    tone: str = Field(description="Genre and mood in a few words")
    secret: str = Field(description="Central mystery the reader uncovers, 1-2 sentences")
    places: list[Place] = Field(description="4-5 connected places from start to deepest")
    characters: list[Character] = Field(description="2-3 living characters (never the reader)")
    objects: list[StoryObject] = Field(description="4-5 portable items used in the endings")
    bad_endings: list[str] = Field(
        description="4 early endings ordered shallow-to-deep, each 'If the reader ..., ...'")
    final_endings: list[str] = Field(description="4 distinct final endings, 1 sentence each")


class Beat(BaseModel):
    location: str = Field(description="Exact name of an allowed bible place")
    event: str = Field(description="1-2 concrete sentences: what happens as a result of the choice")
    characters: list[str] = Field(description="Bible character names present; empty list if none")
    objects: list[str] = Field(description="Bible object names present here; empty list if none")
    gains: list[str] = Field(
        description="NEW bible objects picked up here (never items already in inventory)")
    choices: list[str] = Field(
        description="2 distinct imperative choices (2-10 words), or empty list for an ending")


class BibleAudit(BaseModel):
    check_notes: str = Field(
        description="Brief 2-3 sentence check of place geography, object portability, characters, and endings"
    )
    issues: list[str] = Field(
        description="Concrete logic/physics/consistency bugs only (0-4 short sentences); empty list if solid"
    )


class BranchIssue(BaseModel):
    node_id: str = Field(description="Exact node id like 'n008'")
    problem: str = Field(description="One short sentence: concrete logic bug and fix for this node")


class BranchAudit(BaseModel):
    check_notes: str = Field(
        description="Brief 2-3 sentence check of item continuity, repeated actions, and room logic"
    )
    issues: list[BranchIssue] = Field(
        description="At most 2 genuine logic contradictions on this branch; empty list if coherent"
    )


# ---------- helpers ----------
def log(cfg, level, msg):
    if cfg.get("verbosity", 1) >= level:
        print(msg, flush=True)


def plan_path(cfg):
    return os.path.join(cfg["paths"]["out_dir"], "plan.json")


def save(cfg, plan):
    os.makedirs(cfg["paths"]["out_dir"], exist_ok=True)
    tmp = plan_path(cfg) + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(plan, f, ensure_ascii=False, indent=2)
    os.replace(tmp, plan_path(cfg))


def clean_label(s):
    s = re.sub(r"^\s*\(?\d+[.):]?\s*", "", s)
    return s.strip(" ,.;:")


def norm(s):
    return re.sub(r"^(the|a|an)\s+", "", s.strip().lower())


def _stem_word(w):
    base = re.sub(r"(?:ing|es|ed|s)$", "", w)
    if len(base) >= 4:
        w = base
    return w[:5]


def stems(s):
    return {_stem_word(w) for w in re.findall(r"[a-z]{4,}", s.lower())}


def content_stems(s):
    return stems(s) - STOP_STEMS


def overlap(a, b, ratio=0.6):
    sa, sb = stems(a), stems(b)
    inter = len(sa & sb)
    return bool(sa and sb) and inter >= 2 and inter / min(len(sa), len(sb)) >= ratio


def covered(label, text):
    sl, st = stems(label), stems(text)
    return len(sl) >= 2 and len(sl & st) / len(sl) >= 0.75


def keep_known(items, known):
    out = []
    for item in items:
        il = item.strip().lower()
        for k in known:
            kl = k.lower()
            if il and (kl in il or il in kl) and k not in out:
                out.append(k)
                break
    return out


def uniq(items):
    out = []
    for i in items:
        if i not in out:
            out.append(i)
    return out


def _unique_object_heads(bible):
    heads = []
    for o in bible["objects"]:
        words = re.findall(r"[a-z]+", norm(o["name"]))
        heads.append(words[-1] if words else "")
    counts = Counter(h for h in heads if h)
    return {
        o["name"]: h
        for o, h in zip(bible["objects"], heads)
        if h and len(h) >= 3 and counts[h] == 1 and h not in GENERIC_NOUNS
    }


def text_mentions_object(text, obj_name, unique_heads):
    tl = text.lower()
    core = norm(obj_name)
    if core and re.search(rf"\b{re.escape(core)}\b", tl):
        return True
    head = unique_heads.get(obj_name)
    if head and re.search(rf"\b{re.escape(head)}s?\b", tl):
        return True
    return False


def _unique_char_aliases(bible):
    """Map each character name to unique single-word aliases (e.g. 'Elias Blackwood' -> ['Elias'],
    'Detective Miller' -> ['Miller']), excluding shared surnames and generic titles."""
    char_tokens = []
    for c in bible.get("characters", []):
        toks = [
            t for t in re.findall(r"[A-Za-z]+", c.get("name", ""))
            if len(t) >= 4 and t.lower() not in CHAR_TITLES
        ]
        char_tokens.append((c["name"], toks))
    counts = Counter(t.lower() for _, toks in char_tokens for t in toks)
    return {
        name: [t for t in toks if counts[t.lower()] == 1]
        for name, toks in char_tokens
    }


def text_mentions_name(text, name, aliases=None):
    n = name.strip().lower()
    if not n:
        return False
    tl = text.lower()
    if re.search(rf"\b{re.escape(n)}\b", tl):
        return True
    if aliases:
        for al in aliases.get(name, []):
            if re.search(rf"\b{re.escape(al.lower())}\b", tl):
                return True
    return False


def missing_items(label, bible, have, allow_search=False):
    unique_heads = _unique_object_heads(bible)
    is_search_only = bool(allow_search and SEARCH_ONLY_RE.search(label) and not USE_ITEM_RE.search(label))
    if is_search_only:
        return []
    return [
        o["name"] for o in bible["objects"]
        if o["name"] not in have and text_mentions_object(label, o["name"], unique_heads)
    ]


def missing_item(label, bible, have):
    return bool(missing_items(label, bible, have))


def object_negated_in_text(text, obj_name, unique_heads):
    tl = text.lower()
    terms = [norm(obj_name)]
    head = unique_heads.get(obj_name)
    if head:
        terms.append(head)
    for term in terms:
        if term and re.search(
            rf"\bwithout\s+(?:using\s+|holding\s+|bringing\s+|having\s+|taking\s+)?"
            rf"(?:the\s+|a\s+|an\s+|their\s+|his\s+|her\s+)?{re.escape(term)}s?\b",
            tl,
        ):
            return True
    return False


def place_index(bible, loc_name):
    if not loc_name:
        return None
    place_names = [p["name"] for p in bible["places"]]
    matched = keep_known([loc_name.strip(" []")], place_names)
    if not matched:
        return None
    return place_names.index(matched[0])


def parent_location_for(nodes, node):
    if node.get("parent_location"):
        return node["parent_location"]
    pid = node.get("parent")
    if pid and pid in nodes and nodes[pid].get("beat"):
        return nodes[pid]["beat"].get("location", "")
    return ""


def has_transition(via, event, parent_place, target_place):
    combined = f"{via} {event}".strip()
    if not combined:
        return False
    if PASSAGE_RE.search(combined):
        return True
    if not MOVE_VERB_RE.search(combined):
        return False
    tname = norm(target_place["name"])
    if tname and tname in combined.lower():
        return True
    for p in (parent_place, target_place):
        conn = p.get("connection", "")
        cs = content_stems(conn)
        if cs and (cs & content_stems(combined)):
            return True
    return False


def objects_in_place(bible, place_name):
    if not place_name:
        return []
    pn = norm(place_name)
    return [
        o for o in bible.get("objects", [])
        if norm(o.get("found_in", "")) == pn
    ]


def bible_text(b):
    lines = []
    if b.get("protagonist", "").strip():
        lines.append(f'Protagonist ("you"): {b["protagonist"].strip()}')
    if b.get("protagonist_appearance", "").strip():
        lines.append(f'Protagonist appearance (video): {b["protagonist_appearance"].strip()}')
    lines += [f"Setting: {b['setting']}", f"Tone: {b['tone']}",
              f"Central secret: {b['secret']}", "Places (from the start to the deepest):"]
    for p in b["places"]:
        conn = p.get("connection", "").strip()
        suffix = f" [leads to next via: {conn}]" if conn else ""
        lines.append(f"- {p['name']}: {p['description']}{suffix}")
    lines.append("Characters:")
    for c in b["characters"]:
        app = c.get("appearance", "").strip()
        app_txt = f" Appearance: {app}." if app else ""
        lines.append(f"- {c['name']} ({c['role']}).{app_txt} Knows: {c['knows']} Wants: {c['wants']}")
    lines.append("Key objects:")
    for o in b["objects"]:
        loc = o.get("found_in", "").strip()
        loc_tag = f" [found in: {loc}]" if loc else ""
        lines.append(f"- {o['name']}{loc_tag}: {o['function']}")
    return "\n".join(lines)


def _ancestor_chars(nodes, nid):
    seen = set()
    cur = nodes[nid]["parent"]
    while cur:
        bt = nodes[cur].get("beat")
        if bt:
            seen.update(bt.get("characters", []))
        cur = nodes[cur]["parent"]
    return seen


def extract_opened_obstacles(text):
    opened = set()
    for sent in re.split(r"(?<=[.!?])\s+", (text or "").strip()):
        if not sent:
            continue
        if RESOLVED_OPEN_RE.search(sent) and not PARTIAL_BLOCK_RE.search(sent):
            sl = sent.lower()
            for obs in OBSTACLE_NOUNS:
                if re.search(rf"\b{obs}s?\b", sl):
                    opened.add(obs)
    return opened


def branch_history(nodes, node):
    chain = []
    cur = node.get("parent")
    while cur and cur in nodes:
        chain.append(nodes[cur])
        cur = nodes[cur].get("parent")
    chain.reverse()

    visited_places = []
    past_vias = []
    opened = set()
    seen_chars = set()
    for anc in chain:
        bt = anc.get("beat")
        if bt:
            loc = bt.get("location", "")
            if loc and loc not in visited_places:
                visited_places.append(loc)
            opened.update(extract_opened_obstacles(bt.get("event", "")))
            seen_chars.update(bt.get("characters", []))
        if anc.get("via"):
            past_vias.append(anc["via"])
    if node.get("via"):
        past_vias.append(node["via"])
    return {
        "visited_places": visited_places,
        "past_vias": past_vias,
        "opened_obstacles": opened,
        "seen_chars": seen_chars,
    }


def explicit_move_choice(via, parent_place, target_place):
    """True only when a reader choice explicitly moves into target_place
    (not merely touching a door or object inside parent_place)."""
    v = (via or "").strip()
    if not v or not MOVE_VERB_RE.search(v):
        return False
    vl = v.lower()
    tname = norm(target_place["name"])
    if tname and tname in vl:
        return True
    ts = content_stems(target_place["name"])
    vs = content_stems(v)
    if len(ts) >= 2 and len(ts & vs) >= 2:
        return True
    conn = parent_place.get("connection", "")
    cs = content_stems(conn)
    if cs and (cs & vs):
        return True
    return False


def expected_location(bible, node, nodes):
    """Returns (mode, place_idx): mode is 'fixed' or 'stay_or_next'."""
    places = bible["places"]
    if node["depth"] == 0:
        return "fixed", 0
    parent_loc = parent_location_for(nodes, node)
    pidx = place_index(bible, parent_loc)
    if pidx is None:
        pidx = 0
    if pidx + 1 < len(places) and explicit_move_choice(node.get("via", ""), places[pidx], places[pidx + 1]):
        return "fixed", pidx + 1
    if node.get("role") in ("bad", "final"):
        return "fixed", pidx
    if pidx + 1 < len(places):
        return "stay_or_next", pidx
    return "fixed", pidx


def world_state_text(bible, nodes, node):
    hist = branch_history(nodes, node)
    mode, cur_idx = expected_location(bible, node, nodes)
    cur_name = bible["places"][cur_idx]["name"]
    visited = uniq(hist["visited_places"] + ([cur_name] if mode == "fixed" else []))
    lines = [
        "Visited places (NEVER move back or re-enter): " + (" -> ".join(visited) if visited else cur_name),
        "Past choices already taken (DO NOT REPEAT): "
        + ("; ".join(f'"{v}"' for v in hist["past_vias"]) if hist["past_vias"] else "none yet"),
        "Already opened/resolved obstacles (DO NOT open/force again): "
        + (", ".join(sorted(hist["opened_obstacles"])) if hist["opened_obstacles"] else "none yet"),
        "Characters already met on this path: "
        + (", ".join(sorted(hist["seen_chars"])) if hist["seen_chars"] else "none yet"),
    ]
    return "\n".join(lines)


def slim_bible_text(bible, node, nodes):
    places = bible["places"]
    _, pidx = expected_location(bible, node, nodes)

    local_places = [places[pidx]]
    if pidx + 1 < len(places):
        local_places.append(places[pidx + 1])

    lines = []
    if bible.get("protagonist", "").strip():
        lines.append(f'Protagonist ("you"): {bible["protagonist"].strip()}')
    lines += [
        f"Setting: {bible['setting']}",
        f"Tone: {bible['tone']}",
        f"Central secret: {bible['secret']}",
        "Local places (ONLY these are reachable here):",
    ]
    for i, p in enumerate(local_places):
        if i == 0:
            conn = p.get("connection", "").strip()
            suffix = f" [passage: {conn}]" if conn else ""
            lines.append(f"- [CURRENT] {p['name']}: {p['description']}{suffix}")
        else:
            lines.append(
                f"- [ADJACENT NEXT] {p['name']} "
                "(beyond the passage — do NOT use its interior doors/details until the reader enters it)"
            )

    solo = node["depth"] < 2 and node["role"] == "live"
    if solo:
        lines.append("Characters: None (the reader is alone on this page).")
    else:
        seen = _ancestor_chars(nodes, node["id"])
        target_text = node.get("ending", "") + " " + " ".join(
            nodes[cid].get("ending", "") for cid in node.get("children", [])
        )
        relevant = [
            c for c in bible["characters"]
            if c["name"] in seen or text_mentions_name(target_text, c["name"])
        ]
        if not relevant:
            relevant = bible["characters"]
        lines.append("Characters:")
        for c in relevant:
            lines.append(f"- {c['name']} ({c['role']}). Knows: {c['knows']} Wants: {c['wants']}")

    inv_set = set(node["inventory"])
    cur_name = places[pidx]["name"]
    cur_norm = norm(cur_name)
    held = [o for o in bible["objects"] if o["name"] in inv_set]
    unfound = [o for o in bible["objects"] if o["name"] not in inv_set]
    has_any_found_in = any(o.get("found_in", "").strip() for o in bible["objects"])

    lines.append("Held inventory (already carried — NEVER list in gains or re-find):")
    if held:
        for o in held:
            lines.append(f"- {o['name']}: {o['function']}")
    else:
        lines.append("- none")

    if has_any_found_in:
        here_unfound = [o for o in unfound if norm(o.get("found_in", "")) == cur_norm]
        other_unfound = [o for o in unfound if norm(o.get("found_in", "")) != cur_norm]
        lines.append(
            f"Unfound items located HERE in {cur_name} "
            "(show them here and add to gains when the reader picks them up):"
        )
        if here_unfound:
            for o in here_unfound:
                lines.append(f"- {o['name']}: {o['function']}")
        else:
            lines.append("- none")
        if other_unfound:
            lines.append("Other unfound items (located in OTHER rooms — do NOT use or mention here):")
            for o in other_unfound:
                where = o.get("found_in", "").strip() or "another room"
                lines.append(f"- {o['name']} [in {where}]")
    else:
        lines.append("Unfound bible objects (allowed in objects/gains ONLY if first discovered here):")
        if unfound:
            for o in unfound:
                lines.append(f"- {o['name']}: {o['function']}")
        else:
            lines.append("- none")

    return "\n".join(lines)


# ---------- bible ----------
def normalize_bible(d, fallback_tone=""):
    d["characters"] = [c for c in d["characters"]
                       if c["name"].strip().lower() not in NOT_CHARACTERS]
    for c in d["characters"]:
        name = c.get("name", "").strip()
        role = c.get("role", "").strip()
        wants = c.get("wants", "").strip()
        knows = c.get("knows", "").strip()
        # Recover if extractor swapped character name into 'knows' and wrote description into 'name'
        if len(name.split()) > 3 and knows and 1 <= len(knows.split()) <= 3:
            desc = name
            c["name"] = knows
            m_k = re.search(
                r"\b(?:who\s+)?(?:knows?|remembers?)\s+([^.;]+?)(?:\s+and\s+wants?\b|$)",
                desc,
                re.I,
            )
            c["knows"] = m_k.group(1).strip(" ,.;") if m_k else ""
            if not wants:
                m_w = re.search(r"\bwants?\s+(.+)$", desc, re.I)
                if m_w:
                    c["wants"] = m_w.group(1).strip(" .")
            if not role:
                role = re.split(
                    r"\b(?:who\s+(?:knows?|remembers?|wants?)|,\s*(?:knows?|wants?))\b",
                    desc,
                    maxsplit=1,
                    flags=re.I,
                )[0].strip(" ,.;:-")
                c["role"] = role or "character"
            role = c.get("role", "").strip()
            wants = c.get("wants", "").strip()
            knows = c.get("knows", "").strip()
        if not wants:
            m_w = re.search(r"(?:^|[,;.]\s*)wants?\s+(.+)$", role, re.I)
            if m_w:
                c["wants"] = m_w.group(1).strip(" .")
                cleaned_role = role[:m_w.start()].strip(" ,;.")
                c["role"] = cleaned_role or c.get("name", "").strip()
        if knows.lower() == c.get("name", "").strip().lower():
            c["knows"] = ""
    if not d.get("tone", "").strip() and fallback_tone:
        d["tone"] = fallback_tone
    places = d.get("places", [])
    for idx, pl in enumerate(places):
        pl.setdefault("connection", "")
        conn_raw = pl["connection"].strip()
        next_name = places[idx + 1].get("name", "") if idx + 1 < len(places) else ""
        # Extract real physical passage from description if connection is empty or only repeats next place name
        if (not conn_raw or (next_name and norm(conn_raw) == norm(next_name))):
            m = CONN_SPLIT_RE.search(pl.get("description", ""))
            if m:
                pl["connection"] = m.group(1).strip(" .;")
                pl["description"] = pl["description"][:m.start()].strip(" .;,-")
        conn = re.sub(r"[<>]", "", pl["connection"]).strip(" .;")
        conn = re.sub(r"^(?:leads\s+to\s+)?next\s+via:\s*", "", conn, flags=re.I).strip(" .;")
        # If model wrote "the <Previous Place> via <passage>", extract only the passage
        if idx > 0 and conn:
            prev_names = [norm(p.get("name", "")) for p in places[:idx] if p.get("name")]
            cl = conn.lower()
            if any(pn and pn in cl for pn in prev_names):
                m_via = re.search(r"\bvia\s+(.+)$", conn, re.I)
                if m_via:
                    conn = m_via.group(1).strip(" .;")
        pl["connection"] = "" if idx == len(places) - 1 else conn

    place_names = [pl.get("name", "").strip() for pl in places if pl.get("name", "").strip()]
    for o in d.get("objects", []):
        o.setdefault("found_in", "")
        raw_name = o.get("name", "").strip()
        m_in = re.search(r"\s*\(\s*found\s+in\s*:?\s*([^)]+)\)\s*$", raw_name, re.I)
        if m_in:
            if not o["found_in"].strip():
                o["found_in"] = m_in.group(1).strip()
            raw_name = raw_name[:m_in.start()].strip()
        name = re.sub(r"^(?:a|an|the)\s+", "", raw_name, flags=re.I).strip()
        if name:
            o["name"] = name[0].upper() + name[1:]
        raw_fn = o.get("function", "").strip()
        m_fn = re.search(r"^\s*\(?\s*found\s+in\s*:?\s*([^.;)]+)\)?\s*[-—:;.]?\s*", raw_fn, re.I)
        if m_fn:
            if not o["found_in"].strip():
                o["found_in"] = m_fn.group(1).strip()
            o["function"] = raw_fn[m_fn.end():].strip() or raw_fn
        if o["found_in"].strip() and place_names:
            matched_loc = keep_known([o["found_in"].strip(" []()")], place_names)
            o["found_in"] = matched_loc[0] if matched_loc else ""
    return d


def finalize_bible(b, fallback_tone=""):
    return normalize_bible(b.model_dump(), fallback_tone=fallback_tone)


def bible_enough(d):
    return (len(d["characters"]) >= 2 and len(d["places"]) >= 3 and len(d["objects"]) >= 3
            and len(d["bad_endings"]) >= 3 and len(d["final_endings"]) >= 3)


def _protagonist_in_characters(d, premise=""):
    bad = []
    p_stems = set()
    if premise:
        m = PREMISE_ROLE_RE.search(premise)
        if m:
            raw = re.sub(r"\b([a-z]{4,})(?:est|er)\b", r"\1", m.group(1).lower())
            p_stems = content_stems(raw) - {"world", "earth", "place", "story"}
    for c in d.get("characters", []):
        cname = c.get("name", "")
        role = c.get("role", "")
        combo = f"{cname} {role}".lower()
        if re.search(r"\b(?:reader|protagonist|player|main\s+character)\b", combo):
            bad.append(cname)
            continue
        if p_stems and len(p_stems) >= 2:
            r_raw = re.sub(r"\b([a-z]{4,})(?:est|er)\b", r"\1", combo)
            rs = content_stems(r_raw)
            if len(p_stems & rs) >= 2:
                bad.append(cname)
    return bad


def bible_problems(d, premise=""):
    p = []
    if not bible_enough(d):
        p.append(
            f"incomplete (places={len(d['places'])}, chars={len(d['characters'])}, "
            f"objs={len(d['objects'])}, bad={len(d['bad_endings'])}, final={len(d['final_endings'])})"
        )
    names = [c["name"].strip() for c in d["characters"] if c["name"].strip()]
    bad_char_names = [n for n in names if len(n.split()) > 3 or len(n) > 32]
    if bad_char_names:
        p.append("character name too long (put 1-2 word name in 'name' and description in 'role')")
    initials = sorted(n[0].upper() for n in names)
    if len(initials) >= 3 and all(ord(b) - ord(a) == 1 for a, b in zip(initials, initials[1:])):
        p.append("placeholder names (A, B, C)")
    protag_chars = _protagonist_in_characters(d, premise)
    if protag_chars:
        p.append(
            "reader/protagonist must NOT be listed in characters (the reader is always 'you'): "
            + ", ".join(protag_chars)
        )
    non_portable = [
        o["name"] for o in d["objects"]
        if norm(o["name"]).split()[-1:] and norm(o["name"]).split()[-1] in BANNED_OBJECTS
    ]
    if non_portable:
        p.append("non-portable object(s) must be replaced with pocket-sized items: " + ", ".join(non_portable))
    if any("(" in pl["name"] for pl in d["places"]):
        p.append("odd place names")
    bad_place_names = [
        pl["name"] for pl in d["places"]
        if norm(pl["name"]).split()[-1:] and norm(pl["name"]).split()[-1] in BANNED_PLACE_ENDINGS
    ]
    if bad_place_names:
        p.append("place must be a room/area, not a door/lock: " + ", ".join(bad_place_names))
    if any(n.lower() in pl["name"].lower() for n in names for pl in d["places"]):
        p.append("place named after a character")

    for label, seq in (("places", d["places"]), ("characters", d["characters"]), ("objects", d["objects"])):
        norms = [norm(x["name"]) for x in seq if x.get("name", "").strip()]
        if len(norms) != len(set(norms)):
            p.append(f"duplicate {label}")

    if len(d["places"]) >= 2:
        missing_conn = [
            pl["name"] for pl in d["places"][:-1]
            if not pl.get("connection", "").strip()
            and not PASSAGE_RE.search(pl.get("description", ""))
        ]
        if missing_conn:
            p.append("places missing physical connections")

    bad_vertical = [
        pl["name"] for pl in d.get("places", [])
        if re.search(
            r"\b(?:stairs?|staircase|steps?|ladder)\s+(?:leading|going)\s+up\s+(?:to|into)\s+"
            r"(?:the\s+)?(?:\w+\s+)?(?:cellar|basement|crypt|catacomb|underground|dungeon|sewer|lower\b)",
            f"{pl.get('description', '')} {pl.get('connection', '')}",
            re.I,
        )
    ]
    if bad_vertical:
        p.append(
            "impossible vertical direction (stairs going up into an underground/lower room): "
            + ", ".join(bad_vertical)
        )

    one_shot_objs = [
        o["name"] for o in d.get("objects", [])
        if re.search(r"\b(?:single|one|one\s+final|last)\s+drop\b", o.get("function", ""), re.I)
    ]
    if one_shot_objs:
        p.append(
            "reusable items only (avoid single-drop consumables that run out immediately): "
            + ", ".join(one_shot_objs)
        )

    place_names = [pl["name"] for pl in d.get("places", []) if pl.get("name")]
    if place_names and d.get("objects"):
        missing_loc = [
            o["name"] for o in d["objects"]
            if not o.get("found_in", "").strip()
            or not keep_known([o["found_in"]], place_names)
        ]
        if missing_loc:
            p.append("object(s) missing valid found_in place: " + ", ".join(missing_loc))
        else:
            early_places = {norm(pl["name"]) for pl in d["places"][:max(2, len(d["places"]) - 2)]}
            early_count = sum(1 for o in d["objects"] if norm(o.get("found_in", "")) in early_places)
            if early_count < min(2, len(d["objects"])):
                p.append("place at least 2 objects in the first 2-3 places so the reader can pick them up early")

    all_endings = " ".join(d["bad_endings"] + d["final_endings"])
    unique_heads = _unique_object_heads(d)
    unused_objs = [
        o["name"] for o in d["objects"]
        if not text_mentions_object(all_endings, o["name"], unique_heads)
    ]
    if unused_objs:
        p.append("unused objects in endings: " + ", ".join(unused_objs))

    # Flag bad endings set in an earlier place that require an object found in a deeper place
    place_idx_map = {norm(pl["name"]): i for i, pl in enumerate(d.get("places", [])) if pl.get("name")}
    for ending in d.get("bad_endings", []):
        el = ending.lower()
        mentioned_p = [i for pname, i in place_idx_map.items() if pname and pname in el]
        if not mentioned_p:
            continue
        end_pidx = max(mentioned_p)
        for o in d.get("objects", []):
            fi = place_idx_map.get(norm(o.get("found_in", "")))
            if (
                fi is not None
                and fi > end_pidx
                and text_mentions_object(ending, o["name"], unique_heads)
                and not object_negated_in_text(ending, o["name"], unique_heads)
            ):
                p.append(
                    f"bad ending in {d['places'][end_pidx]['name']} requires item from deeper place "
                    f"{d['places'][fi]['name']}: {o['name']}"
                )

    overloaded = 0
    for ending in d["bad_endings"] + d["final_endings"]:
        n_chars = sum(1 for c in d["characters"] if text_mentions_name(ending, c["name"]))
        n_objs = sum(
            1 for o in d["objects"]
            if text_mentions_object(ending, o["name"], unique_heads)
        )
        if n_chars + n_objs > 4 or len(ending.split()) > 36:
            overloaded += 1
    if overloaded:
        p.append(f"{overloaded} overloaded ending(s) (too long or >4 characters/objects)")
    return p


def audit_bible(cfg, premise, d):
    pcfg = cfg.get("plan", {})
    extra = pcfg.get("options")
    system = load_prompt(cfg, "plan_system.md")
    audit_think = pcfg.get("audit_think", False)
    audit_tokens = pcfg.get("audit_tokens", 700)
    if audit_think:
        audit_tokens = max(audit_tokens, 2400)

    bads_txt = "\n".join(f"- {e}" for e in d["bad_endings"])
    finals_txt = "\n".join(f"- {e}" for e in d["final_endings"])
    log(cfg, 1, "  auditing bible logic...")
    try:
        audit = chat_json(
            cfg, system,
            render(
                load_prompt(cfg, "plan_bible_audit.md"),
                premise=premise,
                bible=bible_text(d),
                bad_endings=bads_txt,
                final_endings=finals_txt,
            ),
            BibleAudit,
            temperature=0.25,
            num_predict=audit_tokens,
            extra_options=extra,
            think=audit_think,
        )
    except Exception as e:
        log(cfg, 1, f"  bible audit skipped (error: {e})")
        return []
    # Split multi-line items cleanly and keep at most 4 concise issues
    issues = []
    for raw in audit.issues:
        for line in (raw or "").splitlines():
            s = line.strip(" -•\t")
            if s:
                issues.append(s)
    return issues[:4]


def make_bible(cfg, premise, skip_audit=False):
    pcfg = cfg.get("plan", {})
    extra = pcfg.get("options")
    system = load_prompt(cfg, "plan_system.md")
    genre = pcfg.get("genre", "the genre and tone suggested by the premise")
    visual_style = (
        (cfg.get("images") or {}).get("style", "").strip()
        or "distinctive cinematic character design suited to the story's setting and tone"
    )
    base_draft_prompt = render(load_prompt(cfg, "plan_bible_draft.md"),
                               premise=premise, genre=genre, visual_style=visual_style)
    fallback = None
    fallback_score = 999
    draft_think = pcfg.get("draft_think", False)
    draft_tokens = pcfg.get("draft_tokens", 2400 if draft_think else 1200)
    if draft_think:
        draft_tokens = max(draft_tokens, 2000)

    avoid_notes = []
    for attempt in range(pcfg.get("retries", 3)):
        draft_prompt = base_draft_prompt
        if avoid_notes:
            draft_prompt += (
                "\n\nAVOID THESE MISTAKES FROM THE PREVIOUS DRAFT:\n"
                + "\n".join(f"- {n}" for n in avoid_notes[-4:])
            )
        try:
            draft = chat_text(cfg, system, draft_prompt,
                              temperature=pcfg.get("bible_temperature", 0.65),
                              num_predict=draft_tokens,
                              temp_bump=0.05 * attempt, extra_options=extra,
                              think=draft_think)
            b = chat_json(cfg, system,
                          render(load_prompt(cfg, "plan_bible_extract.md"), draft=draft),
                          Bible, temperature=0.2, num_predict=1300, extra_options=extra,
                          think=pcfg.get("extract_think", False))
        except Exception as e:
            print(f"  bible attempt {attempt + 1}: error {e}", flush=True)
            continue
        d = finalize_bible(b, fallback_tone=pcfg.get("genre", ""))
        problems = bible_problems(d, premise=premise)
        if problems:
            score = 10 + len(problems)
            if bible_enough(d) and score < fallback_score:
                fallback, fallback_score = d, score
            avoid_notes = list(problems)
            print(f"  bible attempt {attempt + 1}: {', '.join(problems)}, retrying", flush=True)
            continue

        if skip_audit:
            return d

        issues = audit_bible(cfg, premise, d)
        if not issues:
            log(cfg, 1, "  bible audit: clean (0 issues)")
            return d

        score = len(issues)
        if score < fallback_score:
            fallback, fallback_score = d, score
        avoid_notes = issues
        log(cfg, 1, f"  bible attempt {attempt + 1} audit found {len(issues)} issue(s):")
        for iss in issues:
            log(cfg, 1, f"    - {iss}")
        if attempt + 1 < pcfg.get("retries", 3):
            log(cfg, 1, "  regenerating draft with audit feedback...")

    if fallback is not None:
        log(cfg, 1, f"  using best bible candidate (remaining audit/validator notes: {fallback_score})")
        return fallback
    sys.exit("Could not generate a valid bible. Run again or check config.")


# ---------- tree skeleton (built by code) ----------
def classify_bad_endings(bible):
    bads = list(bible["bad_endings"])
    places = bible["places"]
    mid_place = max(1, len(places) // 2)
    early, deep = [], []
    for i, ending in enumerate(bads):
        el = ending.lower()
        matched_indices = [
            idx for idx, pl in enumerate(places)
            if norm(pl["name"]) and norm(pl["name"]) in el
        ]
        if matched_indices:
            if min(matched_indices) < mid_place:
                early.append(ending)
            else:
                deep.append(ending)
        else:
            if i < max(1, len(bads) // 2):
                early.append(ending)
            else:
                deep.append(ending)
    if not early or not deep:
        split = max(1, len(bads) // 2)
        early = bads[:split]
        deep = bads[split:] or bads
    return early, deep


def build_tree(cfg, bible, seed):
    s = cfg["story"]
    max_depth, max_width = s["max_depth"], s["max_width"]
    min_end = s.get("min_ending_depth", 2)
    rng = random.Random(seed)
    nodes = {}

    def new(depth, parent, role):
        nid = f"n{len(nodes) + 1:03d}"
        nodes[nid] = {
            "id": nid, "depth": depth, "parent": parent, "role": role,
            "parent_location": "", "ending": "", "via": "",
            "children": [], "inventory": [],
            "beat": None, "choices": [], "review": [],
        }
        return nid

    frontier = [new(0, None, "live")]
    for depth in range(max_depth):
        nxt = depth + 1
        last = nxt >= max_depth
        both_live = len(frontier) * 2 <= max_width or nxt < min_end
        new_frontier = []
        for pid in frontier:
            if last:
                roles = ["final", "final"]
            elif both_live:
                roles = ["live", "live"]
            else:
                roles = ["live", "bad"]
                rng.shuffle(roles)
            for r in roles:
                cid = new(nxt, pid, r)
                nodes[pid]["children"].append(cid)
                if r == "live":
                    new_frontier.append(cid)
        frontier = new_frontier
    return nodes


def assign_child_endings(bible, node, nodes):
    """Dynamically pick best-fitting bad/final endings for children based on
    current branch location, inventory, depth, and unused endings."""
    places = bible["places"]
    _, cur_idx = expected_location(bible, node, nodes)
    cur_loc = places[cur_idx]["name"]
    nxt_loc = places[cur_idx + 1]["name"] if cur_idx + 1 < len(places) else ""
    inv_set = set(node.get("inventory", []))
    here_objs = {o["name"] for o in objects_in_place(bible, cur_loc)}
    next_objs = {o["name"] for o in objects_in_place(bible, nxt_loc)} if nxt_loc else set()
    has_found_in = any(o.get("found_in", "").strip() for o in bible.get("objects", []))
    unique_heads = _unique_object_heads(bible)
    early_bads, deep_bads = classify_bad_endings(bible)
    hist = branch_history(nodes, node)
    seen_chars = set(hist.get("seen_chars", set())) | set((node.get("beat") or {}).get("characters", []))
    char_aliases = _unique_char_aliases(bible)

    # Collect branch-level bad endings already used on ancestors' bad siblings
    branch_bads = set()
    cur = node.get("id")
    while cur and cur in nodes:
        pid = nodes[cur].get("parent")
        if not pid:
            break
        for sib in nodes[pid].get("children", []):
            if sib != cur and nodes[sib]["role"] == "bad" and nodes[sib].get("ending"):
                branch_bads.add(nodes[sib]["ending"])
        cur = pid

    used_bads = Counter(
        n["ending"] for n in nodes.values() if n["role"] == "bad" and n.get("ending")
    )
    used_finals = Counter(
        n["ending"] for n in nodes.values() if n["role"] == "final" and n.get("ending")
    )

    def score_ending(ending, child_role, child_depth):
        score = 0.0
        el = ending.lower()
        mentioned_places = [
            idx for idx, pl in enumerate(places)
            if norm(pl["name"]) and norm(pl["name"]) in el
        ]
        if mentioned_places:
            if cur_idx in mentioned_places or (cur_idx + 1 in mentioned_places):
                score += 6.0
            else:
                score -= 6.0 * min(abs(cur_idx - m) for m in mentioned_places)
        for o in bible["objects"]:
            if text_mentions_object(ending, o["name"], unique_heads) and not object_negated_in_text(ending, o["name"], unique_heads):
                if o["name"] in inv_set:
                    score += 5.0
                elif o["name"] in here_objs:
                    score += 2.0
                elif child_role == "final" and o["name"] in next_objs:
                    score += 0.5
                elif has_found_in:
                    score -= 6.0
        for ch in bible.get("characters", []):
            cname = ch["name"]
            if text_mentions_name(ending, cname, char_aliases):
                if cname in seen_chars:
                    score += 4.0
                else:
                    score -= 3.5
        if child_role == "bad":
            if child_depth <= 2 and ending in early_bads:
                score += 3.0
            elif child_depth >= 3 and ending in deep_bads:
                score += 3.0
            if ending in branch_bads:
                score -= 8.0
            score -= 2.5 * used_bads[ending]
        else:
            score -= 10.0 * used_finals[ending]
        return score

    for cid in node.get("children", []):
        child = nodes[cid]
        if child["role"] not in ("bad", "final") or child.get("ending"):
            continue
        pool = bible["bad_endings"] if child["role"] == "bad" else bible["final_endings"]
        if not pool:
            continue
        best = max(pool, key=lambda e: score_ending(e, child["role"], child["depth"]))
        child["ending"] = best
        if child["role"] == "bad":
            used_bads[best] += 1
            branch_bads.add(best)
        else:
            used_finals[best] += 1


# ---------- beats ----------
def chain_for(nodes, nid, limit=None):
    path, cur = [], nodes[nid]["parent"]
    while cur:
        path.append(cur)
        cur = nodes[cur]["parent"]
    path.reverse()
    if limit and len(path) > limit:
        path = path[-limit:]
    lines = []
    for i, aid in enumerate(path):
        b = nodes[aid]["beat"]
        line = f"{i + 1}. [{b['location']}] {b['event']}"
        if i + 1 < len(path):
            line += f' (chose: "{nodes[path[i + 1]]["via"]}")'
        lines.append(line)
    return "\n".join(lines)


def consecutive_in_place(nodes, node, loc_name):
    if not loc_name:
        return 0
    count = 0
    cur = node.get("parent")
    while cur and cur in nodes:
        bt = nodes[cur].get("beat")
        if not bt or bt.get("location") != loc_name:
            break
        count += 1
        cur = nodes[cur].get("parent")
    return count


def must_advance_for_live(cfg, bible, node, cur_pidx):
    places = bible["places"]
    if cur_pidx + 1 >= len(places):
        return False
    max_depth = cfg.get("story", {}).get("max_depth", 6)
    next_depth = node["depth"] + 1
    target_idx = min(len(places) - 1, (next_depth * len(places)) // max(1, max_depth))
    return cur_pidx < target_idx


def place_hint(cfg, bible, node, nodes):
    places = bible["places"]
    mode, pidx = expected_location(bible, node, nodes)
    cur = places[pidx]
    if node["depth"] == 0:
        return f"FIXED: {cur['name']} ({cur['description']})."
    if mode == "fixed":
        if pidx > 0 and parent_location_for(nodes, node) != cur["name"]:
            prev_p = places[pidx - 1]
            conn = prev_p.get("connection", "").strip()
            via_txt = f" via {conn}" if conn else ""
            return (f"FIXED: {cur['name']} ({cur['description']}). "
                    f"The reader's choice moved here from {prev_p['name']}{via_txt}. "
                    f"Do NOT stay in {prev_p['name']}.")
        return f"FIXED: {cur['name']} ({cur['description']}; deepest place)."

    nxt = places[pidx + 1]
    conn = cur.get("connection", "").strip()
    via_txt = f" via {conn}" if conn else ""
    if node["role"] != "live":
        return (f"Stay in {cur['name']} UNLESS the reader's choice moves into "
                f"{nxt['name']}{via_txt}. Never teleport to any other place.")
    return (f"Stay in {cur['name']} UNLESS the reader's choice explicitly passes into "
            f"{nxt['name']}{via_txt}. Never jump to non-adjacent places.")


def role_text(node, bible=None, nodes=None):
    if node["depth"] == 0:
        return ("Opening page. Establish who you are (including your defining limitation/weakness and goal "
                "from Protagonist), where you are, and what you see. "
                "No action by the reader yet. Show at most one key object.")
    if node["role"] == "bad":
        return (f'Early ENDING page. Show this exact outcome as the direct result of the '
                f'reader\'s choice: "{node["ending"]}"')
    if node["role"] == "final":
        return (f'FINAL ending page. Resolve the central secret with this exact outcome '
                f'(show the actual resolution, not just finding an item): "{node["ending"]}"')
    base = ("Continue the story with one concrete development (discovery, complication, "
            "or character reaction) moving closer to the central secret. "
            "Do NOT kill or permanently trap the reader on a live page.")
    if bible is not None and nodes is not None:
        _, pidx = expected_location(bible, node, nodes)
        cur_loc = bible["places"][pidx]["name"]
        inv_set = set(node.get("inventory", []))
        here_unfound = [o["name"] for o in objects_in_place(bible, cur_loc) if o["name"] not in inv_set]
        if here_unfound:
            base += (
                f" Unfound item(s) located HERE in {cur_loc}: {', '.join(here_unfound)}. "
                f"When natural to the reader's action, have the reader find and pick up one of them "
                f"(mention it in event, objects, AND gains)."
            )
    return base


def cast_rule(node, nodes=None):
    if node["depth"] < 2 and node["role"] == "live":
        return "The reader is alone: NO characters appear. Return an empty characters list."
    if node["role"] == "bad" and node["depth"] <= 2:
        return ("At most 2 characters appear. If a character appears for the first time on this path, "
                "explicitly show how they step out or arrive — never act as if they were already doing the reader's action.")
    return ("At most 2 characters appear. If a character has not appeared earlier in the path, "
            "show how the reader first notices them arriving or emerging.")


def choices_text(cfg, node, nodes, bible):
    if node["role"] in ("bad", "final"):
        return "Ending page: return an empty list."
    unique_heads = _unique_object_heads(bible)
    inv_set = set(node["inventory"])

    places = bible["places"]
    _, pidx = expected_location(bible, node, nodes)
    cur_place = places[pidx]
    nxt_place = places[pidx + 1] if pidx + 1 < len(places) else None
    must_adv = must_advance_for_live(cfg, bible, node, pidx)
    stayed = consecutive_in_place(nodes, node, cur_place["name"])
    nudge_adv = must_adv or (nxt_place is not None and node["depth"] >= 1 and stayed >= 2)

    lines = [
        "Write exactly 2 distinct imperative choices (2-10 words each). "
        "FUTURE actions only (never repeat any past choice or reopen an already opened door/obstacle). "
        "Use ONLY items in Held inventory or explicitly mentioned in event & objects on this page "
        "(never say 'your <item>' unless already held; never re-take an already held item; "
        "never offer to drop/leave a held item on a live choice). "
        "Never offer to go back or re-enter the current place."
    ]
    for i, cid in enumerate(node["children"], 1):
        k = nodes[cid]
        if k["role"] == "live":
            if nudge_adv and nxt_place is not None:
                conn = cur_place.get("connection", "").strip()
                via_txt = f" via {conn}" if (conn and norm(conn) != norm(nxt_place["name"])) else ""
                verb = "MUST advance" if must_adv else "advance"
                lines.append(
                    f"Choice {i}: {verb} into {nxt_place['name']}{via_txt} "
                    f"(use the physical passage to leave {cur_place['name']})."
                )
            else:
                lines.append(
                    f"Choice {i}: sensible action advancing the story (or moving to the adjacent place)."
                )
        else:
            kind = "reckless or dangerous action" if k["role"] == "bad" else "decisive action"
            needed = [
                o["name"] for o in bible["objects"]
                if o["name"] not in inv_set
                and text_mentions_object(k["ending"], o["name"], unique_heads)
                and not object_negated_in_text(k["ending"], o["name"], unique_heads)
            ]
            item_note = (f" (if using {', '.join(needed)}, show it in event & objects on this page first)"
                         if needed else "")
            lines.append(
                f'Choice {i}: {kind} leading to: "{k["ending"]}". '
                f"Adapt to this page without spoiling the outcome{item_note}."
            )
    return "\n".join(lines)


def _entity_stems(bible):
    s = set()
    for pl in bible.get("places", []):
        s.update(stems(pl["name"]))
    for c in bible.get("characters", []):
        s.update(stems(c["name"]))
    for o in bible.get("objects", []):
        s.update(stems(o["name"]))
    return s


def _stems_match_with_synonyms(out_stems, ev_stems):
    hits = len(out_stems & ev_stems)
    for grp in OUTCOME_SYNONYM_GROUPS:
        if (out_stems & grp) and (ev_stems & grp) and not (out_stems & ev_stems & grp):
            hits += 1
    return hits


def _reader_uses_unheld_item(event_text, obj_name, unique_heads):
    if _unheld_possession_in_text(event_text, obj_name, unique_heads):
        return True
    for sent in re.split(r"(?<=[.!?])\s+", (event_text or "").strip()):
        if text_mentions_object(sent, obj_name, unique_heads) and READER_USE_OBJ_RE.search(sent):
            return True
    return False


def _parent_visible_objects(nodes, node):
    if not nodes:
        return set()
    pid = node.get("parent")
    if not pid or pid not in nodes:
        return set()
    pbt = nodes[pid].get("beat") or {}
    return set(pbt.get("objects", [])) | set(pbt.get("gains", []))


def _ending_problems(beat, node, bible, nodes=None, cur_loc=""):
    p = []
    ending = node.get("ending", "")
    if not ending:
        return p
    ev = beat.event
    es = content_stems(ending)
    bs = content_stems(ev)
    min_hits = 2 if len(es) >= 4 else 1
    if es and len(es & bs) < min_hits:
        p.append("event does not match assigned ending")

    # Outcome-specific stems (excluding pure character/object/place names, with semantic synonyms)
    out_stems = es - _entity_stems(bible)
    if out_stems:
        need_out = 2 if len(out_stems) >= 5 else 1
        if _stems_match_with_synonyms(out_stems, bs) < need_out:
            p.append("event misses the actual resolution/outcome of the ending")

    char_aliases = _unique_char_aliases(bible)
    for c in bible["characters"]:
        if text_mentions_name(ending, c["name"], char_aliases) and not text_mentions_name(ev, c["name"], char_aliases):
            p.append(f"ending missing character {c['name']}")

    unique_heads = _unique_object_heads(bible)
    for o in bible["objects"]:
        if (
            text_mentions_object(ending, o["name"], unique_heads)
            and not object_negated_in_text(ending, o["name"], unique_heads)
            and not text_mentions_object(ev, o["name"], unique_heads)
        ):
            p.append(f"ending missing object {o['name']}")

    # Prevent endings from pulling unavailable items out of thin air
    inv_set = set(node.get("inventory", []))
    parent_vis = _parent_visible_objects(nodes, node)
    here_objs = {o["name"] for o in objects_in_place(bible, cur_loc)}
    available = inv_set | parent_vis | here_objs
    phantom_used = []
    unplanned = []
    for o in bible["objects"]:
        oname = o["name"]
        if oname in available:
            continue
        if _reader_uses_unheld_item(ev, oname, unique_heads):
            phantom_used.append(oname)
        elif text_mentions_object(ev, oname, unique_heads) and not text_mentions_object(ending, oname, unique_heads):
            unplanned.append(oname)
    if phantom_used:
        p.append(
            "ending claims reader uses unavailable item not in inventory or room: "
            + ", ".join(phantom_used)
        )
    if unplanned:
        p.append("ending introduces unplanned item: " + ", ".join(unplanned))

    # Ensure ending reacts to the reader's choice (via)
    via = node.get("via", "")
    if via:
        vs = content_stems(via)
        shared_entity = any(
            text_mentions_name(via, c["name"], char_aliases) and text_mentions_name(ev, c["name"], char_aliases)
            for c in bible["characters"]
        ) or any(
            text_mentions_object(via, o["name"], unique_heads) and text_mentions_object(ev, o["name"], unique_heads)
            for o in bible["objects"]
        )
        if vs and not (vs & bs) and not shared_entity:
            p.append("ending ignores the reader's chosen action")

    if beat.gains:
        p.append("ending must have empty gains")
    if beat.choices:
        p.append("ending must have no choices")
    return p


VIA_ANCHOR_RE = re.compile(
    r"\b(bridge|archway|door|doorway|gate|gates|basin|fountain|shelf|shelves|"
    r"jar|jars|pedestal|stairs?|staircase|ramp|torch|wall|vent|window|hatch|"
    r"grate|trapdoor|tunnel|ladder|mirror|chest|box|crate|safe|desk|pillar|"
    r"bookshelf|chain|chains|altar|corridor|hallway|passage|cellar|vault|lock|latch)\b",
    re.I,
)
GIVEN_AWAY_RE = re.compile(
    r"\byou\b[^,.;!?]{0,35}\b(?:hand|hands|give|gives|trade|trades|exchange|exchanges|"
    r"drop|drops|leave|leaves|discard|discards|smash|smashes|shatter|shatters|"
    r"break|breaks|throw|throws|toss|tosses|shove|shoves)\b",
    re.I,
)


def _via_anchor_terms(via, bible=None):
    """Concrete physical landmarks/targets named in a choice that the next scene must visibly react to."""
    anchors = []
    for m in VIA_ANCHOR_RE.finditer(via or ""):
        w = m.group(1).lower()
        base = w[:-1] if w.endswith("s") and w not in ("stairs",) else w
        if base not in anchors:
            anchors.append(base)
    return anchors


def _unheld_possession_in_text(text, obj_name, unique_heads):
    tl = text.lower()
    terms = [norm(obj_name)]
    head = unique_heads.get(obj_name)
    if head:
        terms.append(head)
    for term in terms:
        if not term:
            continue
        if re.search(rf"\byour\s+(?:\w+\s+)?{re.escape(term)}s?\b", tl):
            return True
        if re.search(
            rf"\b{re.escape(term)}s?\s+(?:from|out\s+of|in)\s+your\s+(?:\w+\s+)?"
            rf"(?:hand|hands|pocket|grip|grasp|arm|satchel|bag|belt|pack|fist)\b",
            tl,
        ):
            return True
        if re.search(
            rf"\b{re.escape(term)}s?\s+(?:that\s+)?you\s+(?:clutch|hold|carry|grip|grasp|keep|have)\b",
            tl,
        ):
            return True
        if re.search(
            rf"\b(?:while\s+|you\s+(?:are\s+)?)(?:holding|carrying|clutching)\s+(?:the\s+|a\s+|an\s+)?{re.escape(term)}s?\b",
            tl,
        ):
            return True
    return False


def _char_takes_item(event_text, obj_name, char_names, unique_heads):
    last_char = None
    for sent in re.split(r"(?<=[.!?])\s+", (event_text or "").strip()):
        sent_chars = [c for c in char_names if text_mentions_name(sent, c)]
        if sent_chars:
            last_char = sent_chars[-1]
        if not text_mentions_object(sent, obj_name, unique_heads):
            continue
        if not CHAR_TAKE_VERB_RE.search(sent):
            continue
        has_actor = bool(sent_chars) or bool(last_char and re.search(r"\b(?:he|she|they)\b", sent, re.I))
        if has_actor:
            if not re.search(r"\b(?:hands?|gives?|offers?|tosses?|passes?)\b.*\b(?:you|reader)\b", sent, re.I):
                return True
    return False


def _items_given_away(event_text, inv_items, unique_heads):
    lost = []
    for sent in re.split(r"(?<=[.!?])\s+", (event_text or "").strip()):
        if not GIVEN_AWAY_RE.search(sent):
            continue
        for item in inv_items:
            if text_mentions_object(sent, item, unique_heads) and item not in lost:
                # Don't mark as lost if sentence says you smash/use it ON something without breaking the item itself,
                # unless the verb is hand/give/trade/exchange/drop/leave/discard or item is direct object of smash/break
                if re.search(r"\b(?:hand|give|trade|exchange|drop|leave|discard)\b", sent, re.I):
                    lost.append(item)
                else:
                    core = norm(item)
                    head = unique_heads.get(item)
                    terms = [t for t in (core, head) if t]
                    if any(
                        re.search(rf"\b(?:smash|shatter|break|throw|toss)\w*\s+(?:the\s+|your\s+)?{re.escape(t)}s?\b", sent, re.I)
                        for t in terms
                    ):
                        lost.append(item)
    return lost


def beat_problems(beat, node, bible, nodes, cfg=None):
    p = []
    n_ev = len(beat.event.split())
    if n_ev < 6 or n_ev > 70:
        p.append("event length")

    names_c = [c["name"] for c in bible["characters"]]
    names_o = [o["name"] for o in bible["objects"]]
    place_names = [pl["name"] for pl in bible["places"]]
    unique_heads = _unique_object_heads(bible)
    hist = branch_history(nodes, node)

    # Location & spatial continuity
    mode, exp_idx = expected_location(bible, node, nodes)
    exp_loc = place_names[exp_idx]
    loc = keep_known([beat.location.strip(" []")], place_names)
    if not loc:
        p.append("unknown location")
    elif mode == "fixed":
        if loc[0] != exp_loc:
            p.append(f"location must be {exp_loc}")
    else:
        parent_loc = parent_location_for(nodes, node)
        if parent_loc and loc[0] != parent_loc:
            pidx = place_index(bible, parent_loc)
            cidx = place_index(bible, loc[0])
            if pidx is not None and cidx is not None:
                if abs(cidx - pidx) > 1:
                    p.append("spatial teleport to non-adjacent place")
                elif not has_transition(node["via"], beat.event,
                                        bible["places"][pidx], bible["places"][cidx]):
                    p.append("location changed without passage transition")

    cur_loc = loc[0] if loc else exp_loc
    cur_pidx = place_index(bible, cur_loc)
    if cur_pidx is None:
        cur_pidx = exp_idx

    # Inventory, gains & ownership invariants
    inv_set = set(node["inventory"])
    known_gains = keep_known(beat.gains, names_o)
    dup_gains = [g for g in known_gains if g in inv_set]
    if dup_gains:
        p.append("duplicate gain already in inventory: " + ", ".join(dup_gains))

    unmentioned_gains = [
        g for g in known_gains if not text_mentions_object(beat.event, g, unique_heads)
    ]
    if unmentioned_gains:
        p.append(
            "gain not mentioned in event (describe picking it up or remove from gains): "
            + ", ".join(unmentioned_gains)
        )

    stolen_gains = [
        g for g in known_gains if _char_takes_item(beat.event, g, names_c, unique_heads)
    ]
    if stolen_gains:
        p.append(
            "cannot gain item held/taken by another character: " + ", ".join(stolen_gains)
        )

    phantom_owned = [
        o["name"] for o in bible["objects"]
        if o["name"] not in inv_set
        and _unheld_possession_in_text(beat.event, o["name"], unique_heads)
    ]
    if phantom_owned:
        p.append(
            "event claims reader already holds unheld item (remove 'your/from your hand'): "
            + ", ".join(phantom_owned)
        )

    # Solo invariant check (depth < 2 live)
    solo = node["depth"] < 2 and node["role"] == "live"
    if solo:
        known_chars = keep_known(beat.characters, names_c)
        mentioned_chars = [
            n for n in names_c
            if text_mentions_name(beat.event, n)
            or any(text_mentions_name(ch, n) for ch in beat.choices)
        ]
        if known_chars or mentioned_chars:
            p.append("character appears before depth 2")

    # Role-specific checks
    if node["role"] in ("bad", "final"):
        p.extend(_ending_problems(beat, node, bible, nodes=nodes, cur_loc=cur_loc))
    elif node["role"] == "live":
        if LIVE_FATAL_RE.search(beat.event):
            p.append("live page cannot kill or permanently trap the reader (save fatal outcome for an ending)")

        # Ensure live beat directly reacts to the reader's chosen action (via) and establishes new room entry
        parent_loc = parent_location_for(nodes, node)
        if parent_loc and cur_loc and norm(parent_loc) != norm(cur_loc):
            cur_n = norm(cur_loc)
            if cur_n and not re.search(rf"\b{re.escape(cur_n)}\b", beat.event.lower()):
                p.append(f"event moves into a new room without showing entry into {cur_loc}")

        via = node.get("via", "")
        if via:
            anchors = _via_anchor_terms(via, bible)
            ev_l = beat.event.lower()
            entered_room = bool(
                parent_loc and cur_loc and norm(parent_loc) != norm(cur_loc)
                and re.search(rf"\b{re.escape(norm(cur_loc))}\b", ev_l)
            )
            if entered_room:
                anchors = [a for a in anchors if a not in ("passage", "corridor", "hallway")]
            missing_anchors = [a for a in anchors if not re.search(rf"\b{re.escape(a)}s?\b", ev_l)]
            vs = content_stems(via)
            bs = content_stems(beat.event)
            if anchors and len(missing_anchors) == len(anchors) and not (vs & bs) and not entered_room:
                p.append(f"event ignores the reader's chosen action (must show: {', '.join(anchors[:2])})")
            elif anchors and any(a in ("bridge", "fountain", "basin", "torch", "jars", "jar", "pedestal") for a in missing_anchors):
                key_miss = [a for a in missing_anchors if a in ("bridge", "fountain", "basin", "torch", "jars", "jar", "pedestal")]
                p.append(f"event skips chosen action target (must show: {', '.join(key_miss)})")

        # If live event explicitly describes the reader picking up an unfound item, ensure it's in gains
        missed_gains = []
        for sent in re.split(r"(?<=[.!?])\s+", (beat.event or "").strip()):
            if not READER_PICKUP_RE.search(sent):
                continue
            for o in bible["objects"]:
                oname = o["name"]
                if (
                    oname not in inv_set
                    and oname not in known_gains
                    and text_mentions_object(sent, oname, unique_heads)
                    and not _char_takes_item(sent, oname, names_c, unique_heads)
                    and oname not in missed_gains
                ):
                    missed_gains.append(oname)
        if missed_gains:
            p.append("event shows you picking up item — add to gains: " + ", ".join(missed_gains))

        # When bible specifies found_in, reject reader using an unheld item that belongs to another room
        has_found_in = any(o.get("found_in", "").strip() for o in bible.get("objects", []))
        if has_found_in:
            parent_vis = _parent_visible_objects(nodes, node)
            here_objs = {o["name"] for o in objects_in_place(bible, cur_loc)}
            live_avail = inv_set | set(known_gains) | parent_vis | here_objs
            wrong_room_use = [
                o["name"] for o in bible["objects"]
                if o["name"] not in live_avail
                and _reader_uses_unheld_item(beat.event, o["name"], unique_heads)
            ]
            if wrong_room_use:
                p.append(
                    "event uses item not in inventory or this room: " + ", ".join(wrong_room_use)
                )

        labels = [clean_label(c) for c in beat.choices][:2]
        held_after = inv_set | set(known_gains)
        # An object in beat.objects only counts as available if actually mentioned in beat.event
        visible_in_event = {
            o for o in keep_known(beat.objects, names_o)
            if text_mentions_object(beat.event, o, unique_heads)
        }
        have = held_after | visible_in_event
        opened_now = hist["opened_obstacles"] | extract_opened_obstacles(beat.event)
        visited_set = set(hist["visited_places"]) | {cur_loc}

        if len(labels) != 2:
            p.append("choices count")
        else:
            if any(not 2 <= len(l.split()) <= 12 for l in labels):
                p.append("choices length (keep 2-10 words)")
            if labels[0].lower() == labels[1].lower():
                p.append("identical choices")
            if any(overlap(l, pv) for l in labels for pv in hist["past_vias"]):
                p.append("choice repeats a previous action from this path")
            if any(covered(l, beat.event) for l in labels):
                p.append("choice already happened in event")

            # Forbid reopening already opened obstacles
            reopened = []
            for l in labels:
                if REOPEN_VERB_RE.search(l):
                    ll = l.lower()
                    for obs in opened_now:
                        if re.search(rf"\b{obs}s?\b", ll) and obs not in reopened:
                            reopened.append(obs)
            if reopened:
                p.append("choice tries to reopen already opened " + ", ".join(reopened))

            # Forbid moving back into current or already visited place
            bad_moves = []
            for l in labels:
                if PASSAGE_RE.search(l):
                    ll = l.lower()
                    for vloc in visited_set:
                        vn = norm(vloc)
                        if vn and vn in ll and vloc not in bad_moves:
                            bad_moves.append(vloc)
            if bad_moves:
                p.append("choice re-enters current or visited place: " + ", ".join(bad_moves))

            # Forbid re-acquiring held items or saying "your <unheld item>"
            reacq = []
            unheld_poss = []
            for l in labels:
                if ACQUIRE_VERB_RE.search(l):
                    for h in held_after:
                        if text_mentions_object(l, h, unique_heads) and h not in reacq:
                            reacq.append(h)
                for o in bible["objects"]:
                    if o["name"] not in held_after and _unheld_possession_in_text(l, o["name"], unique_heads):
                        if o["name"] not in unheld_poss:
                            unheld_poss.append(o["name"])
            if reacq:
                p.append("choice tries to re-take/find already held item: " + ", ".join(reacq))
            if unheld_poss:
                p.append("choice calls unheld item 'your ...': " + ", ".join(unheld_poss))

            unavail = uniq(
                item for l in labels
                for item in missing_items(l, bible, have, allow_search=True)
            )
            if unavail:
                p.append(
                    f"choice uses unavailable item ({', '.join(unavail)}): "
                    f"mention it visibly in event & objects or remove from choice"
                )

            # Enforce choice-to-scene grounding (no unmotivated 'carve a symbol' / unseen mechanism)
            cur_pl_obj = bible["places"][cur_pidx] if cur_pidx < len(bible["places"]) else {}
            cur_pl_txt = f"{cur_pl_obj.get('description', '')} {cur_pl_obj.get('connection', '')}"
            ungrounded = _ungrounded_choice_nouns(labels, beat.event, bible=bible, extra_allowed_text=cur_pl_txt)
            if ungrounded:
                desc = "; ".join(f"'{noun}' in \"{lbl}\"" for noun, lbl in ungrounded[:2])
                p.append(
                    f"unmotivated choice detail not introduced in event ({desc} — "
                    f"visibly show and motivate it in event or rewrite choice)"
                )

            # Enforce room progression schedule on live child when needed
            if cfg is not None and must_advance_for_live(cfg, bible, node, cur_pidx):
                nxt_p = bible["places"][cur_pidx + 1]
                cur_p = bible["places"][cur_pidx]
                for i, cid in enumerate(node.get("children", [])):
                    if i < len(labels) and nodes[cid]["role"] == "live":
                        if not explicit_move_choice(labels[i], cur_p, nxt_p):
                            conn = cur_p.get("connection", "").strip()
                            via_txt = f" via {conn}" if (conn and norm(conn) != norm(nxt_p["name"])) else ""
                            p.append(f"choice {i + 1} must advance into {nxt_p['name']}{via_txt}")
    return p


def _beat_problem_score(problems):
    """Weighted severity score so broken structural failures (like choices count or teleports)
    never beat candidates with minor warnings."""
    score = 0
    for prob in problems:
        if any(k in prob for k in ("choices count", "unknown location", "spatial teleport", "cannot kill")):
            score += 10
        elif any(k in prob for k in ("unavailable item", "duplicate gain", "reopen", "cannot gain", "unheld")):
            score += 4
        elif any(k in prob for k in ("re-take", "ignores the reader", "does not match", "re-enters", "unmotivated choice detail")):
            score += 3
        else:
            score += 1
    return score


def fill_beat(cfg, plan, node, extra_fix=""):
    pcfg = cfg.get("plan", {})
    nodes, bible = plan["nodes"], plan["bible"]
    if node["role"] == "live":
        assign_child_endings(bible, node, nodes)

    system = load_prompt(cfg, "plan_system.md")
    ctx_limit = cfg["story"].get("context_pages", 6)
    base_user = render(
        load_prompt(cfg, "plan_beat.md"),
        premise=plan["premise"],
        bible=slim_bible_text(bible, node, nodes),
        chain=chain_for(nodes, node["id"], limit=ctx_limit) or "This is the first page.",
        world_state=world_state_text(bible, nodes, node),
        inventory=", ".join(node["inventory"]) or "nothing",
        via_line=(f'The reader chose: "{node["via"]}"' if node["via"]
                  else "Nothing yet. This is the opening page."),
        place_hint=place_hint(cfg, bible, node, nodes),
        role_text=role_text(node, bible, nodes),
        cast_rule=cast_rule(node, nodes),
        choices_text=choices_text(cfg, node, nodes, bible),
    )
    if extra_fix:
        base_user += "\n\nCRITICAL AUDIT FIX TO APPLY: " + extra_fix.strip()

    beat_think = pcfg.get("beat_think", False)
    beat_tokens = pcfg.get("beat_tokens", 1400 if beat_think else 450)
    if beat_think:
        beat_tokens = max(beat_tokens, 1200)

    best, best_p, best_score = None, None, 10**9
    last_problems = []
    base_retries = pcfg.get("retries", 3)
    attempt = 0
    while attempt < base_retries or (
        attempt == base_retries
        and node["role"] == "live"
        and best_p is not None
        and "choices count" in best_p
    ):
        user = base_user
        if last_problems:
            user += "\n\nFIX FROM PREVIOUS ATTEMPT: " + "; ".join(last_problems) + "."
            if "choices count" in last_problems:
                user += " MUST return exactly 2 concrete imperative choices (3-9 words each) in `choices`."
        try:
            beat = chat_json(
                cfg, system, user, Beat,
                temperature=pcfg.get("beat_temperature", 0.5),
                num_predict=beat_tokens, temp_bump=0.08 * attempt,
                extra_options=pcfg.get("options"),
                think=beat_think,
            )
        except Exception as e:
            print(f"  attempt {attempt + 1}: error {e}", flush=True)
            attempt += 1
            continue
        problems = beat_problems(beat, node, bible, nodes, cfg=cfg)
        sc = _beat_problem_score(problems)
        if best is None or sc < best_score:
            best, best_p, best_score = beat, problems, sc
        if not problems:
            break
        last_problems = problems
        print(f"  attempt {attempt + 1}: {', '.join(problems)}, retrying", flush=True)
        attempt += 1
    if best is None:
        raise RuntimeError("model returned no valid answer")

    names_c = [c["name"] for c in bible["characters"]]
    names_o = [o["name"] for o in bible["objects"]]
    place_names = [pl["name"] for pl in bible["places"]]
    unique_heads = _unique_object_heads(bible)
    parent_loc = parent_location_for(nodes, node)
    ev_text = best.event.strip()

    # Deterministic inventory invariant: no gains on endings, never re-gain held items,
    # and never silently gain an item not mentioned in event or held by another character
    if node["role"] in ("bad", "final"):
        gains = []
    else:
        gains = [
            g for g in keep_known(best.gains, names_o)
            if g not in node["inventory"]
            and text_mentions_object(ev_text, g, unique_heads)
            and not _char_takes_item(ev_text, g, names_c, unique_heads)
        ]

    # Deterministic spatial invariant: honor fixed transitions and clamp invalid jumps
    mode, exp_idx = expected_location(bible, node, nodes)
    exp_loc = place_names[exp_idx]
    loc = keep_known([best.location.strip(" []")], place_names)
    review = list(best_p)
    if mode == "fixed":
        final_loc = exp_loc
        review = [r for r in review if r != f"location must be {exp_loc}"]
    elif loc:
        final_loc = loc[0]
        if parent_loc and final_loc != parent_loc:
            pidx = place_index(bible, parent_loc)
            cidx = place_index(bible, final_loc)
            if pidx is not None and cidx is not None and (
                abs(cidx - pidx) > 1
                or not has_transition(node["via"], ev_text,
                                      bible["places"][pidx], bible["places"][cidx])
            ):
                final_loc = parent_loc
                if "location clamped to parent" not in review:
                    review.append("location clamped to parent")
    else:
        final_loc = parent_loc or place_names[0]

    solo = node["depth"] < 2 and node["role"] == "live"
    char_aliases = _unique_char_aliases(bible)
    if solo:
        final_chars = []
    else:
        ev_chars = [n for n in names_c if text_mentions_name(ev_text, n, char_aliases)]
        final_chars = uniq(keep_known(best.characters, names_c) + ev_chars)

    # Keep only objects actually referenced in event, choices, or gains (prevents 5-item dump)
    ref_text = ev_text + " " + " ".join(best.choices or [])
    final_objs = uniq([
        o for o in keep_known(best.objects, names_o)
        if text_mentions_object(ref_text, o, unique_heads)
    ] + gains)

    node["beat"] = {
        "location": final_loc,
        "event": ev_text,
        "characters": final_chars,
        "objects": final_objs,
        "gains": gains,
    }
    node["review"] = review
    if node["role"] == "live":
        labels = [clean_label(c) for c in best.choices][:2]
        if len(labels) != 2 or any(len(l.split()) < 2 for l in labels):
            labels = ["Move on carefully", "Look for another way"]
            node["review"].append("placeholder choices")
        lost_items = set(_items_given_away(ev_text, node["inventory"], unique_heads))
        inv = [i for i in uniq(node["inventory"] + gains) if i not in lost_items]
        for cid, label in zip(node["children"], labels):
            nodes[cid]["via"] = label
            nodes[cid]["inventory"] = inv
            nodes[cid]["parent_location"] = final_loc
        node["choices"] = [{"label": l, "target": c} for l, c in zip(labels, node["children"])]


# ---------- readable export ----------
def export_md(cfg, plan):
    b, nodes = plan["bible"], plan["nodes"]
    meta_tag = ""
    if plan.get("story_name") or plan.get("version"):
        parts = [p for p in (plan.get("story_name"), plan.get("version")) if p]
        meta_tag = f" [{' / '.join(parts)}]"
    L = [f"# Plan{meta_tag}: {plan['premise']}", "", "## Bible", "", bible_text(b), "",
         "Bad endings:"] + [f"- {e}" for e in b["bad_endings"]] + \
        ["", "Final endings:"] + [f"- {e}" for e in b["final_endings"]]
    if nodes:
        L += ["", "## Page tree", ""]

        def walk(nid, indent):
            n = nodes[nid]
            bt = n["beat"] or {"location": "?", "event": "(not planned yet)", "gains": []}
            tag = {"live": "", "bad": " [BAD END]", "final": " [FINAL END]"}[n["role"]]
            flag = " (REVIEW: " + ", ".join(n["review"]) + ")" if n["review"] else ""
            gain = f" (gains: {', '.join(bt['gains'])})" if bt.get("gains") else ""
            L.append(f"{'  ' * indent}- **{nid}**{tag}{flag} [{bt['location']}] {bt['event']}{gain}")
            for c in n["choices"]:
                L.append(f"{'  ' * (indent + 1)}- > {c['label']}")
                walk(c["target"], indent + 2)

        walk("n001", 0)
    os.makedirs(cfg["paths"]["out_dir"], exist_ok=True)
    with open(os.path.join(cfg["paths"]["out_dir"], "plan.md"), "w", encoding="utf-8") as f:
        f.write("\n".join(L) + "\n")


def _branch_summary_text(nodes, leaf_id):
    path = []
    cur = leaf_id
    while cur and cur in nodes:
        path.append(cur)
        cur = nodes[cur].get("parent")
    path.reverse()
    lines = []
    for i, nid in enumerate(path):
        n = nodes[nid]
        bt = n["beat"]
        inv = ", ".join(n.get("inventory", [])) or "none"
        gains = f" | gains: {', '.join(bt['gains'])}" if bt.get("gains") else ""
        role_tag = f" [{n['role'].upper()}]" if n["role"] != "live" else ""
        ending_note = f' | target ending: "{n["ending"]}"' if n.get("ending") else ""
        line = f"{nid}{role_tag} [{bt['location']}] (inv: {inv}{gains}){ending_note}: {bt['event']}"
        if i + 1 < len(path):
            line += f'\n  -> chose: "{nodes[path[i + 1]]["via"]}"'
        lines.append(line)
    return "\n".join(lines)


def _reset_descendants(nodes, nid):
    stack = list(nodes[nid].get("children", []))
    reset_ids = []
    while stack:
        cid = stack.pop(0)
        child = nodes[cid]
        child["beat"] = None
        child["choices"] = []
        child["review"] = []
        reset_ids.append(cid)
        stack.extend(child.get("children", []))
    return reset_ids


def audit_and_repair_branches(cfg, plan, max_repairs=5):
    pcfg = cfg.get("plan", {})
    nodes = plan["nodes"]
    extra = pcfg.get("options")
    system = load_prompt(cfg, "plan_system.md")
    audit_think = pcfg.get("audit_think", False)
    audit_tokens = pcfg.get("audit_tokens", 700)
    if audit_think:
        audit_tokens = max(audit_tokens, 2400)

    final_leaves = [nid for nid, n in nodes.items() if n["role"] == "final" and n.get("beat")]
    if not final_leaves:
        return

    log(cfg, 1, f"Auditing {len(final_leaves)} full branches with think={audit_think}...")
    pending_fixes = {}
    for leaf_id in final_leaves:
        try:
            res = chat_json(
                cfg, system,
                render(
                    load_prompt(cfg, "plan_branch_audit.md"),
                    premise=plan["premise"],
                    branch=_branch_summary_text(nodes, leaf_id),
                ),
                BranchAudit,
                temperature=0.25,
                num_predict=audit_tokens,
                extra_options=extra,
                think=audit_think,
            )
        except Exception as e:
            log(cfg, 1, f"  branch {leaf_id} audit skipped ({e})")
            continue
        for iss in res.issues[:2]:
            nid = iss.node_id.strip()
            prob = iss.problem.strip()
            if nid in nodes and prob and nid not in pending_fixes:
                pending_fixes[nid] = prob

    # Also queue any node left with critical deterministic review flags
    critical_markers = (
        "placeholder choices",
        "re-take/find already held item",
        "unavailable item",
        "ignores the reader",
        "cannot kill",
    )
    for nid, n in nodes.items():
        if nid in pending_fixes or not n.get("beat"):
            continue
        crit = [r for r in n.get("review", []) if any(m in r for m in critical_markers)]
        if crit:
            pending_fixes[nid] = "Fix validator issue(s): " + "; ".join(crit)

    if not pending_fixes:
        log(cfg, 1, "  branch audit: all branches clean (0 issues)")
        return

    # Repair in topological order (shallowest first), capped by max_repairs
    targets = sorted(pending_fixes.items(), key=lambda kv: nodes[kv[0]]["depth"])[:max_repairs]
    log(cfg, 1, f"  branch audit found {len(pending_fixes)} issue(s); repairing {len(targets)} node(s)...")
    repaired_set = set()
    for nid, prob in targets:
        if nid in repaired_set:
            continue
        node = nodes[nid]
        if node.get("beat") is None:
            continue
        log(cfg, 1, f"  repairing {nid}: {prob}")
        node_backup = copy.deepcopy(node)
        children_backup = {
            cid: {
                "via": nodes[cid].get("via", ""),
                "inventory": list(nodes[cid].get("inventory", [])),
                "parent_location": nodes[cid].get("parent_location", ""),
            }
            for cid in node.get("children", [])
        }
        old_review = list(node.get("review", []))
        old_choices = [c["label"] for c in node.get("choices", [])]
        old_gains = list(node["beat"].get("gains", []))
        old_loc = node["beat"].get("location", "")
        t = time.time()
        fill_beat(cfg, plan, node, extra_fix=prob)
        new_review = list(node.get("review", []))
        worse = ("placeholder choices" in new_review) or (len(new_review) > len(old_review))
        if worse:
            nodes[nid] = node_backup
            for cid, cdata in children_backup.items():
                nodes[cid].update(cdata)
            save(cfg, plan)
            log(cfg, 1, f"    repair rolled back (degraded: {', '.join(new_review)}) in {time.time() - t:.0f} s")
            continue

        repaired_set.add(nid)
        save(cfg, plan)
        log(cfg, 1, f"    repaired in {time.time() - t:.0f} s")

        new_choices = [c["label"] for c in node.get("choices", [])]
        new_gains = list(node["beat"].get("gains", []))
        new_loc = node["beat"].get("location", "")
        if node["role"] == "live" and (new_choices != old_choices or new_gains != old_gains or new_loc != old_loc):
            reset_ids = _reset_descendants(nodes, nid)
            log(cfg, 1, f"    cascading update to {len(reset_ids)} descendant(s): {', '.join(reset_ids)}")
            for cid in reset_ids:
                child = nodes[cid]
                log(cfg, 1, f"    [cascade] {cid} {child['role']}, depth {child['depth']}")
                tc = time.time()
                fill_beat(cfg, plan, child)
                repaired_set.add(cid)
                save(cfg, plan)
                log(cfg, 1, f"      done in {time.time() - tc:.0f} s")


# ---------- main ----------
def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("premise", nargs="?", help="Story premise text (optional when using --story)")
    ap.add_argument("--config")
    ap.add_argument("--story", help="Path to story YAML/JSON file (e.g. stories/akrum.yaml)")
    ap.add_argument("--style-file", help="Optional visual style preset YAML/JSON (guides character appearance in bible)")
    ap.add_argument("--out-name", help="Story folder name under out/ (creates out/<name>/v{N})")
    ap.add_argument("--version", help="Use a specific version folder (e.g. v1 or 1)")
    ap.add_argument("--resume", action="store_true", help="Resume the latest version folder instead of creating v{N+1}")
    ap.add_argument("--bible-only", action="store_true")
    ap.add_argument("--skip-audit", action="store_true")
    ap.add_argument("--audit-only", action="store_true")
    args = ap.parse_args()
    cfg = load_config(args.config)
    style_name = apply_style_file(cfg, style_file=args.style_file, story_file=args.story)
    if style_name:
        log(cfg, 1, f"Using visual style for bible design: {style_name}")
    pcfg = cfg.get("plan", {})

    resolved = resolve_plan_output(
        cfg,
        story_file=args.story,
        out_name=args.out_name,
        version=args.version,
        resume=args.resume,
        audit_only=args.audit_only,
        premise_arg=args.premise,
    )
    cfg["paths"]["out_dir"] = resolved["out_dir"]
    effective_premise = resolved["premise"]
    out_dir = cfg["paths"]["out_dir"]
    if resolved["story_name"]:
        log(cfg, 1, f"Story: {resolved['story_name']} ({resolved['version']}) -> {out_dir}")

    if os.path.exists(plan_path(cfg)):
        with open(plan_path(cfg), encoding="utf-8") as f:
            plan = json.load(f)
        normalize_bible(plan["bible"], fallback_tone=pcfg.get("genre", ""))
        log(cfg, 1, f"Resuming existing plan: {plan_path(cfg)}")
        if args.audit_only and not plan.get("nodes"):
            issues = audit_bible(cfg, plan["premise"], plan["bible"])
            if issues:
                log(cfg, 1, "Bible audit issues:")
                for iss in issues:
                    log(cfg, 1, f"  - {iss}")
            else:
                log(cfg, 1, "Bible audit: clean (0 issues)")
            return
    else:
        if not effective_premise:
            sys.exit(
                'Usage: uv run python src/make_plan.py --story stories/akrum.yaml [--resume] [--bible-only]\n'
                '   or: uv run python src/make_plan.py "story premise" --out-name akrum [--bible-only]'
            )
        t = time.time()
        log(cfg, 1, "Generating story bible...")
        plan = {
            "story_name": resolved["story_name"],
            "version": resolved["version"],
            "premise": effective_premise,
            "bible": make_bible(cfg, effective_premise, skip_audit=args.skip_audit),
            "nodes": {},
        }
        save(cfg, plan)
        export_md(cfg, plan)
        log(cfg, 1, f"  bible done in {time.time() - t:.0f} s")

    if args.bible_only:
        if args.story:
            nxt = f"uv run python src/make_plan.py --story {args.story} --resume"
        elif args.out_name:
            nxt = f"uv run python src/make_plan.py --out-name {args.out_name} --resume"
        else:
            nxt = "uv run python src/make_plan.py"
        log(cfg, 1, f"Bible ready in {plan_path(cfg)}; next run: {nxt}")
        return

    if not plan["nodes"]:
        plan["nodes"] = build_tree(cfg, plan["bible"], pcfg.get("seed", 7))
        save(cfg, plan)

    if not args.audit_only:
        todo = [n for n in plan["nodes"].values() if n["beat"] is None]
        total = len(plan["nodes"])
        start_idx = total - len(todo) + 1
        for done, node in enumerate(todo, start=start_idx):
            log(cfg, 1, f"[{done}/{total}] {node['id']} {node['role']}, depth {node['depth']}")
            t = time.time()
            fill_beat(cfg, plan, node)
            save(cfg, plan)
            log(cfg, 1, f"  done in {time.time() - t:.0f} s")

    if not args.skip_audit and pcfg.get("branch_audit", True):
        audit_and_repair_branches(cfg, plan)

    export_md(cfg, plan)
    review = [n["id"] for n in plan["nodes"].values() if n["review"]]
    log(cfg, 1, f"Done: {plan_path(cfg)} and {os.path.join(out_dir, 'plan.md')}")
    if review:
        log(cfg, 1, "Pages to review by hand: " + ", ".join(review))


if __name__ == "__main__":
    main()
