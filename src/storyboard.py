import argparse
import json
import os
import re
import sys
import time

from pydantic import BaseModel, Field

from prompt_utils import load_prompt, render
from llm import chat_json, load_config
from make_plan import text_mentions_name
from story_paths import apply_style_file, resolve_story_output


QUOTE_SEG_RE = re.compile(r'("([^"]+)"|“([^”]+)”)')

BEAT_SHOT_DEFAULTS = {
    "hook": ("medium establishing POV shot", "slow push-in", "urgent, gripping"),
    "orientation": ("wide vertical establishing shot", "slow pan right", "measured, atmospheric"),
    "approach": ("over-the-shoulder tracking shot", "forward drift", "tense, deliberate"),
    "discovery": ("tight close-up insert shot", "slow zoom-in", "curious, hushed"),
    "interaction": ("medium close-up", "subtle handheld drift", "focused, taut"),
    "turning_point": ("dramatic low-angle medium shot", "slow push-in", "sharp, rising urgency"),
    "escalation": ("tight dutch-angle medium shot", "creeping push-in", "breathless, urgent"),
    "complication": ("intense close-up", "subtle tremor zoom", "sharp tension"),
    "climax": ("high-contrast dramatic close-up", "decisive push-in", "intense, climactic"),
    "cliffhanger": ("frozen dramatic medium close-up", "slow suspense zoom", "low, suspenseful pause"),
    "resolution": ("slow pull-back wide shot", "gentle pull-back", "grave, final"),
}

BEAT_MUSIC_DEFAULTS = {
    "hook": "immediate low sub-bass hit, tense pulse",
    "orientation": "sparse atmospheric drone",
    "approach": "steady muffled heartbeat pulse",
    "discovery": "delicate eerie metallic texture",
    "interaction": "tight minimalist tension bed",
    "turning_point": "swelling dark synth / strings",
    "escalation": "rising rhythmic tension build",
    "complication": "sharp dissonance, tightening pulse",
    "climax": "dramatic crescendo and impact hit",
    "cliffhanger": "sudden drop to eerie sustained hum",
    "resolution": "slow decaying dark chord",
}

SFX_PATTERNS = [
    (re.compile(r"\b(?:step|steps|footsteps?|walk|stride|pace|boots?)\b", re.I), "measured footsteps on floor"),
    (re.compile(r"\b(?:door|gate|archway|hatch|trapdoor|hinge|creak|groan|swing)\b", re.I), "heavy door hinges creaking"),
    (re.compile(r"\b(?:lock|latch|key|click|tumbler|bolt|unlock)\b", re.I), "metallic lock mechanism clicking"),
    (re.compile(r"\b(?:whisper|murmur|breath|sigh|gasp|echo)\b", re.I), "soft eerie whisper echo"),
    (re.compile(r"\b(?:fire|flame|torch|ember|spark|crackl|burn|lantern|candle)\b", re.I), "subtle crackling flame"),
    (re.compile(r"\b(?:water|drip|rain|puddle|splash|damp|flood)\b", re.I), "hollow echoing water drips"),
    (re.compile(r"\b(?:glass|shatter|crack|snap|break|crunch|splinter)\b", re.I), "sharp cracking impact"),
    (re.compile(r"\b(?:wind|draft|breeze|gust|howl|air)\b", re.I), "cold air draft rushing"),
    (re.compile(r"\b(?:metal|iron|brass|steel|chain|clang|clink|scrape|grind)\b", re.I), "cold metallic scrape"),
    (re.compile(r"\b(?:paper|page|book|parchment|scroll|rustl|leather)\b", re.I), "dry paper rustling"),
    (re.compile(r"\b(?:heart|pulse|thump|rumble|tremble|shake|vibrat)\b", re.I), "low deep rumble"),
    (re.compile(r"\b(?:alarm|hum|buzz|static|beep|console|screen|electric)\b", re.I), "low electronic hum"),
]


VALID_CONTINUITY_MODES = {
    "establishing",
    "continue_prev",
    "insert_detail",
    "reaction_reverse",
    "transition_out",
}


class FrameDirection(BaseModel):
    index: int
    continuity_mode: str = "continue_prev"
    shot_type: str
    camera_move: str
    delivery: str
    music_mood: str
    sfx: list[str] = Field(default_factory=list)
    image_prompt: str
    motion_prompt: str


class ShortDirectorPlan(BaseModel):
    ambience: str
    scene_anchor: str = ""
    frames: list[FrameDirection]


def _slug(name):
    return re.sub(r"[^a-z0-9]+", "_", (name or "").strip().lower()).strip("_") or "location"


def _infer_continuity_mode(frame, idx, total_story, has_npc=False):
    """Deterministic film-grammar continuity_mode for a story shot."""
    brole = (frame.get("beat_role") or "").lower()
    if idx == 1:
        return "establishing"
    if idx >= total_story:
        return "transition_out"
    if brole in ("discovery", "interaction"):
        return "insert_detail" if brole == "discovery" else "continue_prev"
    if brole in ("complication", "turning_point", "climax") or (has_npc and idx in (2, 4, 6)):
        return "reaction_reverse"
    # Alternate continue_prev / reaction_reverse to create lively shot-reverse-shot cinema rhythm
    return "continue_prev" if idx % 2 == 0 else "reaction_reverse"


def _split_sentences_local(text):
    parts = [s.strip() for s in re.split(r"(?<=[.!?…])\s+", (text or "").strip()) if s.strip()]
    return parts or ([(text or "").strip()] if (text or "").strip() else [])


def resplit_node_shots(node, vcfg, target_shot_sec=5.0):
    """Re-segment an existing node's prose into cinematic ~4-5.5s shots (matching 5s I2V clips 1:1)
    strictly along sentence boundaries, preserving full narration and trailing choice/ending card."""
    from write_story import _beat_roles

    frames = node.get("frames") or []
    story_frames = [f for f in frames if f.get("kind") == "story"]
    card_frames = [f for f in frames if f.get("kind") != "story"]
    if not story_frames:
        return False

    wps = float((vcfg or {}).get("words_per_sec", 2.20))
    target_words = max(7.0, float(target_shot_sec) * wps)
    max_words = max(10.0, target_words * 1.28)

    # Always reconstruct from original untouched prose paragraphs (100% lossless & idempotent)
    all_sents = []
    source_blocks = [p.strip() for p in (node.get("paragraphs") or []) if (p or "").strip()]
    if not source_blocks and (node.get("text") or "").strip():
        source_blocks = [p.strip() for p in re.split(r"\n\s*\n", node["text"]) if p.strip()]
    if not source_blocks:
        source_blocks = [fr.get("text", "") for fr in story_frames]
    for blk in source_blocks:
        all_sents.extend(_split_sentences_local(blk))
    if not all_sents:
        return False

    # Pack sentences greedily into ~target_shot_sec beats (only split very long multi-clause sentences > 2.1x target)
    expanded = []
    for s in all_sents:
        wc = len(s.split())
        if wc > target_words * 2.1:
            # Split at semicolon / comma-conjunction near midpoint (avoid dangling em-dash)
            clauses = re.split(r"(?<=;)\s+|,\s+(?=(?:and|but|while|as|then|yet|or|so)\b)", s)
            if len(clauses) >= 2:
                buf = ""
                for cl in clauses:
                    cand = f"{buf} {cl}".strip() if buf else cl.strip()
                    if buf and len(cand.split()) > max_words:
                        expanded.append(buf)
                        buf = cl.strip()
                    else:
                        buf = cand
                if buf:
                    expanded.append(buf)
                continue
        expanded.append(s)

    chunks = []
    cur = ""
    for s in expanded:
        cand = f"{cur} {s}".strip() if cur else s
        cur_w = len(cur.split()) if cur else 0
        cand_w = len(cand.split())
        # Don't cut if current shot is still tiny (<9 words, e.g. "The air reeks of rot and oil.")
        if cur and cur_w >= 9 and (cand_w > max_words or (cur_w >= target_words * 0.72 and abs(cand_w - target_words) > abs(cur_w - target_words))):
            chunks.append(cur)
            cur = s
        else:
            cur = cand
    if cur:
        # Avoid tiny <8-word orphan shot at the end
        if chunks and len(cur.split()) < 8:
            chunks[-1] = chunks[-1] + " " + cur
        else:
            chunks.append(cur)

    roles = _beat_roles(node.get("role", "live"), len(chunks))
    new_frames = []
    cur_sec = 0.0
    for i, text in enumerate(chunks):
        dur = round(max(3.2, len(text.split()) / wps), 1)
        end_sec = round(cur_sec + dur, 1)
        new_frames.append({
            "index": i + 1,
            "kind": "story",
            "beat_role": roles[min(i, len(roles) - 1)],
            "start_sec": round(cur_sec, 1),
            "end_sec": end_sec,
            "duration_sec": dur,
            "text": text,
        })
        cur_sec = end_sec

    for cf in card_frames:
        card_dur = float(cf.get("duration_sec") or (
            vcfg.get("choice_card_sec", 11) if cf.get("kind") == "choice" else vcfg.get("ending_card_sec", 6)
        ))
        end_sec = round(cur_sec + card_dur, 1)
        ncf = dict(cf)
        ncf["index"] = len(new_frames) + 1
        ncf["start_sec"] = round(cur_sec, 1)
        ncf["end_sec"] = end_sec
        ncf["duration_sec"] = card_dur
        ncf.pop("storyboard", None)
        new_frames.append(ncf)
        cur_sec = end_sec

    node["frames"] = new_frames
    node["estimated_duration_sec"] = round(cur_sec, 1)
    return True


def _pick_hero_indices(story_frames, hero_count="all"):
    """Select which story frame indices (1-based) to animate via I2V.
    Passing 'all' (or -1) animates every story frame for a full animated Short."""
    n = len(story_frames)
    if n == 0:
        return set()
    if isinstance(hero_count, str) and hero_count.strip().lower() == "all":
        return {f["index"] for f in story_frames}
    cnt = int(hero_count)
    if cnt < 0:
        return {f["index"] for f in story_frames}
    if cnt == 0:
        return set()
    hero_count = min(cnt, n)
    # Priority: Frame 1 (hook - scroll stopper), final story frame (cliffhanger/climax),
    # then midpoint discovery/turning_point/climax
    priority = [1]
    by_role = {f.get("beat_role"): f["index"] for f in story_frames}
    for r in ("climax", "cliffhanger", "turning_point", "complication", "discovery"):
        idx = by_role.get(r)
        if idx and idx not in priority:
            priority.append(idx)
    if n not in priority:
        priority.append(n)
    for i in range(1, n + 1):
        if i not in priority:
            priority.append(i)
    return set(priority[:hero_count])


def _infer_speaker(before_text, after_text, present_chars, bible_chars):
    """Infer who speaks a quoted dialogue segment from surrounding attribution."""
    char_map = {c["name"]: c for c in (bible_chars or [])}
    candidates = [
        name for name in (present_chars or [])
        if not re.search(r"\bmute\b", (char_map.get(name) or {}).get("role", ""), re.I)
    ]
    nearby = f"{before_text[-80:]} {after_text[:60]}"
    for name in candidates:
        if text_mentions_name(nearby, name):
            return name
        first = name.split()[0]
        if len(first) >= 4 and text_mentions_name(nearby, first):
            return name
    if len(candidates) == 1:
        return candidates[0]
    return "character"


def parse_voiceover_segments(text, delivery, present_chars=None, bible_chars=None):
    """Split a frame's spoken text into ordered narrator / character TTS segments."""
    text = (text or "").strip()
    if not text:
        return []
    segments = []
    pos = 0
    for m in QUOTE_SEG_RE.finditer(text):
        before = text[pos:m.start()].strip()
        if before:
            segments.append({
                "speaker": "narrator",
                "delivery": delivery,
                "text": before,
                "pause_after_ms": 220,
            })
        spoken = (m.group(2) or m.group(3) or "").strip()
        if spoken:
            speaker = _infer_speaker(text[:m.start()], text[m.end():], present_chars, bible_chars)
            segments.append({
                "speaker": speaker,
                "delivery": "in-character dialogue",
                "text": spoken,
                "pause_after_ms": 300,
            })
        pos = m.end()
    tail = text[pos:].strip()
    if tail:
        segments.append({
            "speaker": "narrator",
            "delivery": delivery,
            "text": tail,
            "pause_after_ms": 350,
        })
    if segments:
        segments[-1]["pause_after_ms"] = 400
    return segments


def _extract_baseline_sfx(text, limit=2):
    found = []
    for pat, cue in SFX_PATTERNS:
        if pat.search(text or "") and cue not in found:
            found.append(cue)
            if len(found) >= limit:
                break
    return found or ["subtle room tone shift"]


def _baseline_ambience(location, loc_desc, setting):
    base = (loc_desc or setting or location or "enclosed atmospheric space").strip().rstrip(".")
    words = base.split()[:14]
    return f"continuous ambient room tone matching {' '.join(words)}"


def _ambient_motion_cue(location, loc_desc, setting):
    """Genre-agnostic natural environmental motion cue matched to the location/setting."""
    blob = f"{location} {loc_desc} {setting}".lower()
    if re.search(r"\b(?:desert|sand|dune|sunbaked|sun-scorched|wasteland|arid|heat|oasis|courtyard)\b", blob):
        return "windblown desert sand, shimmering heat haze, and drifting dry dust in harsh sunlight"
    if re.search(r"\b(?:swamp|marsh|shore|bog|mire|water|river|lake|pond|rain|wet|reed)\b", blob):
        return "drifting mist, gently rippling water, and swaying reeds"
    if re.search(r"\b(?:snow|ice|frost|glacier|tundra|blizzard|frozen)\b", blob):
        return "drifting snow flurries, cold wind gusts, and swirling frost"
    if re.search(r"\b(?:forest|jungle|woods|grove|glade|willow|tree|thicket|garden|meadow)\b", blob):
        return "swaying foliage, dappled shifting light, and drifting air motes"
    if re.search(r"\b(?:cave|cavern|crypt|dungeon|vault|corridor|hall|chamber|archive|cellar|ruin|temple)\b", blob):
        return "drifting dust motes in shafts of light and subtle shifting shadows"
    return "subtle drifting dust motes and natural atmospheric environment motion"


def _fallback_protagonist_appearance(bible):
    """Fallback visual card for older stories whose bible lacks protagonist_appearance."""
    raw = ((bible or {}).get("protagonist") or "").strip()
    if not raw:
        return ""
    s = re.sub(r"^\s*you\s+are\s+", "", raw, flags=re.I)
    s = re.split(r"\s*[—–-]{1,2}\s*your\s+goal\b|\.\s+your\s+goal\b", s, maxsplit=1, flags=re.I)[0]
    s = re.sub(r"\byour\b", "their", s, flags=re.I)
    return _clean_prompt_fragment(s.rstrip(".,;: "), 28)


def _clean_prompt_fragment(text, max_words=32):
    s = re.sub(r"\s+", " ", (text or "").strip())
    words = s.split()
    if len(words) > max_words:
        s = " ".join(words[:max_words]).rstrip(",;:")
    return s


# Distinct middle-shot fallbacks (waist-up / low-angle / OTS / dutch-angle — avoids repetitive standing portraits & extra-leg glitches)
CINEMATIC_MEDIUM_CYCLE = [
    ("medium waist-up three-quarter tracking shot, character moving forward with urgent body language", "smooth lateral tracking", "hero_in_set", "continue_prev"),
    ("dramatic low-angle medium shot looking up past foreground terrain at hunched character in motion", "slow tilt up", "hero_in_set", "continue_prev"),
    ("tight over-the-shoulder medium shot looking past character shoulder into ominous environment ahead", "forward drift", "hero_in_set", "reaction_reverse"),
    ("dutch-angle dynamic medium shot, character crouched low in tense defensive stance", "creeping zoom-in", "hero_in_set", "continue_prev"),
]

_OBJECT_INSERT_RE = re.compile(
    r"\b(?:glint|gleam|metal|hook|key|note|coin|letter|blade|knife|ring|symbol|sigil|mark|scratch|clue|device|badge|shard|amulet|scroll|blood|footprints?|tracks?|half-buried|buried in|lying in|resting on|carved into|rusted|etched|plaque|inscription|pedestal|relic|pitcher)\b",
    re.I,
)
_DISTANT_POV_RE = re.compile(
    r"\b(?:distant|echoes?|echoing|far away|horizon|voices?,?\s+growing|approaching|looms? in|from afar|across the|in the distance|something large|shadow shifts?|watching (?:you|from))\b",
    re.I,
)
_HANDS_ACTION_RE = re.compile(
    r"\b(?:pull(?:s|ing)?|grab(?:s|bing)?|grasp(?:s|ing)?|pick(?:s|ing)?\s+up|reach(?:es|ing)?|crouch(?:es|ing)?\s+low|lift(?:s|ing)?|pry(?:ing)?|open(?:s|ing)?|turn(?:s|ing)?\s+the|fingers?|hands?|clutch(?:es|ing)?|grip(?:s|ping)?)\b",
    re.I,
)
_FACE_REACTION_RE = re.compile(
    r"\b(?:eyes?\s+(?:scan|widen|narrow|dart|fix|lock)|warm to the touch|cold to the touch|pulse|heart\s+(?:pounds?|pounding|races?)|breath\s+(?:catches|hitches)|staring|dread|shivers?|listen(?:s|ing)?|gasp(?:s|ing)?|realize|vision\s+blurs?|sweat|squint(?:s|ing)?)\b",
    re.I,
)
_LOWER_BODY_CLAUSE_RE = re.compile(
    r"[^.;,]*\b(?:legs?|toes?|feet|foot|boots?|shoes?|knees?|ankles?|sandals?)\b[^.;,]*[.;,]?",
    re.I,
)


def _trim_lower_body_cues(char_card):
    """For close-up shots (face/eyes/hands), strip leg/foot/knee mentions so diffusion models
    do not hallucinate extra limbs inside a portrait or hand close-up."""
    if not char_card:
        return ""
    cleaned = _LOWER_BODY_CLAUSE_RE.sub("", char_card)
    cleaned = re.sub(r"\s{2,}", " ", cleaned).strip(" ,;.")
    return cleaned or _clean_prompt_fragment(char_card, 18)


def _to_visual_action(text, max_words=28, third_person=True):
    """Turn 2nd-person narration into crisp visual scene description."""
    s = _clean_prompt_fragment(text, max_words=max_words)
    if third_person:
        s = re.sub(r"\byour\b", "the character's", s, flags=re.I)
        s = re.sub(r"\byourself\b", "themselves", s, flags=re.I)
        s = re.sub(r"\bYou\b", "The character", s)
        s = re.sub(r"\byou\b", "the character", s)
    return s


def _pick_cinematic_shot(frame, idx, total_story, has_npc=False, prev_ref_mode=None):
    """Content-aware, 100% genre-agnostic film-grammar shot & reference-mode selector.
    Returns (shot_type, camera_move, delivery, ref_mode, continuity_mode)."""
    brole = (frame.get("beat_role") or frame.get("kind") or "story").lower()
    ftext = (frame.get("text") or "").strip()
    _, _, delivery = BEAT_SHOT_DEFAULTS.get(brole, ("medium shot", "slow push-in", "steady, immersive"))

    # 1. Opening establishing shot: always place character in the vast set
    if idx == 1:
        rm = "hero_with_npc" if has_npc else "hero_in_set"
        return (
            "wide establishing shot, character framed small in vast atmospheric environment, back three-quarter view, deep sense of scale",
            "slow crane push-in",
            delivery,
            rm,
            "establishing",
        )

    # 2. Final cliffhanger / transition-out shot
    if idx >= total_story:
        rm = "hero_with_npc" if has_npc else "hero_in_set"
        return (
            "dramatic wide cliffhanger shot from behind character facing the ominous path ahead",
            "slow pull-back reveal",
            delivery,
            rm,
            "transition_out",
        )

    # 3. Content-aware middle shots (insert object / hands / face reaction / distant POV)
    has_obj = bool(_OBJECT_INSERT_RE.search(ftext))
    has_hands = bool(_HANDS_ACTION_RE.search(ftext))
    has_pov = bool(_DISTANT_POV_RE.search(ftext))
    has_face = bool(_FACE_REACTION_RE.search(ftext))

    # Pure macro object insert (NO protagonist in ref -> sharp object focus, zero blur/cloning!)
    if has_obj and not has_hands and not has_pov and prev_ref_mode != "set_only":
        return (
            "sharp macro close-up insert shot focused tightly on the object/detail on the ground, crisp foreground texture, blurred atmospheric background, NO character in frame",
            "slow macro push-in",
            delivery,
            "set_only",
            "insert_detail",
        )

    # Tight hands / interaction close-up (protagonist ref ONLY -> clean anatomy on hands/upper torso)
    if has_hands and prev_ref_mode != "hands_closeup":
        return (
            "tight close-up shot of the character's hands and upper torso interacting closely with the object, dramatic rim lighting",
            "subtle handheld push-in",
            delivery,
            "hero_closeup",
            "insert_detail",
        )

    # Wide ominous environment / distant threat POV (NO protagonist in ref -> pure eerie world!)
    if has_pov and prev_ref_mode != "set_only":
        return (
            "wide atmospheric POV environment shot looking deep into the atmospheric distance where a threat or mystery lurks, dramatic depth, NO protagonist in frame",
            "slow creeping pan across environment",
            delivery,
            "set_only",
            "reaction_reverse",
        )

    # Dramatic face & eyes reaction close-up (protagonist ref ONLY -> expressive acting!)
    if has_face and prev_ref_mode != "hero_closeup":
        return (
            "dramatic close-up portrait of the character's face and eyes reacting sharply with tension, strong dramatic rim side lighting, shallow blurred background",
            "tight suspense push-in",
            delivery,
            "hero_closeup",
            "reaction_reverse",
        )

    # 4. Rotating waist-up / low-angle / OTS / dutch-angle medium shots (avoids repetitive standing full-body)
    st, cm, rm, cont_m = CINEMATIC_MEDIUM_CYCLE[(idx - 2) % len(CINEMATIC_MEDIUM_CYCLE)]
    if has_npc:
        rm = "hero_with_npc"
    return st, cm, delivery, rm, cont_m


def build_baseline_frame_storyboard(frame, node, bible, cfg, is_hero=False, total_story_frames=7, prev_ref_mode=None):
    """Build a deterministic, production-ready voiceover + audio + visual storyboard for one frame."""
    imgs = (cfg or {}).get("images") or {}
    style = (imgs.get("style") or "").strip()
    neg_prompt = (imgs.get("negative_prompt") or "").strip()
    char_card = (
        (imgs.get("character_card") or "").strip()
        or ((bible or {}).get("protagonist_appearance") or "").strip()
        or _fallback_protagonist_appearance(bible)
    )
    vctx = node.get("visual_context") or {}
    loc = vctx.get("location") or (node.get("beat") or {}).get("location", "")
    loc_desc = vctx.get("location_description", "")
    tone = vctx.get("tone") or (bible or {}).get("tone", "") or "cinematic suspense"
    setting = (bible or {}).get("setting", "")
    present_chars = vctx.get("characters") or (node.get("beat") or {}).get("characters", [])
    bible_chars = (bible or {}).get("characters", [])
    char_app_map = {c.get("name", ""): (c.get("appearance") or "").strip() for c in bible_chars}

    brole = frame.get("beat_role", frame.get("kind", "story"))
    shot_type, cam_move, delivery, ref_mode, cont_mode = _pick_cinematic_shot(
        frame, int(frame.get("index", 1)), max(1, int(total_story_frames)),
        has_npc=bool(present_chars), prev_ref_mode=prev_ref_mode,
    )
    music_mood = BEAT_MUSIC_DEFAULTS.get(brole, "subtle cinematic tension bed")
    ambience = _baseline_ambience(loc, loc_desc, setting)

    if frame["kind"] == "story":
        ftext = frame.get("text", "")
        vo_segs = parse_voiceover_segments(ftext, delivery, present_chars, bible_chars)
        sfx = _extract_baseline_sfx(ftext, limit=2)
        anim_mode = "i2v" if is_hero else "ken_burns"
        vis_action = _to_visual_action(ftext, max_words=28, third_person=(ref_mode != "set_only"))
        short_loc = _clean_prompt_fragment(loc_desc, 16)
        short_tone = _clean_prompt_fragment(tone, 10)
        eff_style = style or "cinematic film still, moody volumetric lighting, detailed textures, shallow depth of field"

        if ref_mode == "set_only":
            # Pure environment / macro object insert: NEVER mention protagonist so Kontext stays razor-sharp!
            prompt_parts = [
                f"{shot_type}, vertical 9:16 composition",
                f"scene focus: {vis_action}",
                f"environment: {loc} ({short_loc})" if short_loc else f"environment: {loc}",
                f"mood: {short_tone}",
                eff_style,
                "crisp sharp focal detail, no characters, no people, no protagonist in frame, clean uncluttered lower third, no text, no watermarks",
            ]
        elif ref_mode == "hero_closeup":
            # Tight face/eyes/hands close-up: strip leg/toe/knee details so model never hallucinates stray limbs!
            upper_card = _trim_lower_body_cues(char_card)
            prompt_parts = [
                f"{shot_type}, vertical 9:16 composition",
                f"action: {vis_action}",
                f"character upper features: {upper_card}" if upper_card else "",
                f"background atmosphere: {loc}, {short_tone}",
                eff_style,
                "crisp sharp focus on face/hands in upper-middle frame, clean uncluttered lower third, no text, no watermarks",
            ]
        else:
            prompt_parts = [
                f"{shot_type}, vertical 9:16 composition",
                f"action: {vis_action}",
                f"location: {loc} ({short_loc})" if short_loc else f"location: {loc}",
            ]
            if present_chars:
                c_descs = [
                    f"{cn} ({char_app_map[cn]})" if char_app_map.get(cn) else cn
                    for cn in present_chars
                ]
                prompt_parts.append(f"characters visible: {'; '.join(c_descs)}")
            if char_card:
                prompt_parts.append(f"protagonist: {char_card}")
            prompt_parts.extend([
                f"mood: {short_tone}",
                eff_style,
                "anatomically accurate natural pose, crisp silhouette framed in upper-middle center, clean uncluttered lower third, no text, no watermarks",
            ])

        image_prompt = ", ".join(p for p in prompt_parts if p)

        if anim_mode == "i2v":
            # Pure physical action + camera move (NO static style/flickering spam that causes noisy static I2V!)
            motion_action = _to_visual_action(ftext, max_words=24, third_person=True).rstrip(".")
            amb_motion = _ambient_motion_cue(loc, loc_desc, setting)
            if ref_mode == "set_only":
                motion_prompt = (
                    f"{cam_move.capitalize()}. {motion_action}. "
                    f"Natural atmospheric motion in {loc}: {amb_motion}, smooth steady camera, consistent lighting."
                )
            else:
                motion_prompt = (
                    f"{cam_move.capitalize()}. {motion_action}. "
                    f"Smooth natural character body and cloth movement, {amb_motion}, steady camera, consistent character anatomy and lighting."
                )
        else:
            motion_prompt = f"FFmpeg 2.5D Ken Burns: {cam_move} (5% smooth scale/pan across {frame.get('duration_sec', 8)}s)"

        return {
            "voiceover": {
                "full_text": ftext,
                "delivery": delivery,
                "segments": vo_segs,
            },
            "audio": {
                "ambience": ambience,
                "music_mood": music_mood,
                "sfx": sfx,
            },
            "visual": {
                "animation_mode": anim_mode,
                "continuity_mode": cont_mode,
                "ref_mode": ref_mode,
                "shot_type": shot_type,
                "camera_move": cam_move,
                "image_prompt": image_prompt,
                "negative_prompt": neg_prompt,
                "motion_prompt": motion_prompt,
            },
            "source": "baseline",
        }

    if frame["kind"] == "choice":
        choices = frame.get("choices") or [c.get("label", "") for c in node.get("choices", [])]
        vo_line = (
            f"What do you do? Option one: {choices[0]}. Or option two: {choices[1]}."
            if len(choices) >= 2
            else "What do you do next?"
        )
        return {
            "voiceover": {
                "full_text": vo_line,
                "delivery": "direct, punchy call-to-action",
                "segments": [{
                    "speaker": "narrator",
                    "delivery": "direct, punchy call-to-action",
                    "text": vo_line,
                    "pause_after_ms": 500,
                }],
            },
            "audio": {
                "ambience": ambience,
                "music_mood": "suspenseful ticking tension hold",
                "sfx": ["low cinematic tension boom"],
            },
            "visual": {
                "animation_mode": "card_overlay",
                "shot_type": "darkened last-frame blur with safe-zone choice cards",
                "camera_move": "static subtle vignette pulse",
                "image_prompt": "",
                "motion_prompt": "Blur & dim previous frame to 35% brightness; animate Choice A and Choice B inside safe_zone_px.",
            },
            "source": "baseline",
        }

    # Ending card
    end_role = frame.get("role", node.get("role", "final"))
    title = "DEAD END" if end_role == "bad" else "THE END"
    vo_line = "Dead end. Try another path." if end_role == "bad" else "The end. Comment which choice you would make."
    return {
        "voiceover": {
            "full_text": vo_line,
            "delivery": "grave, resonant close",
            "segments": [{
                "speaker": "narrator",
                "delivery": "grave, resonant close",
                "text": vo_line,
                "pause_after_ms": 600,
            }],
        },
        "audio": {
            "ambience": ambience,
            "music_mood": "final resolving bass drone fade-out",
            "sfx": ["deep resonant closing chime"],
        },
        "visual": {
            "animation_mode": "card_overlay",
            "shot_type": f"darkened final frame with centered '{title}' card in safe zone",
            "camera_move": "slow fade to black",
            "image_prompt": "",
            "motion_prompt": f"Dim previous frame and fade in '{title}' inside safe_zone_px.",
        },
        "source": "baseline",
    }


def attach_baseline_storyboard(node, bible, cfg, vcfg, force=False):
    """Attach baseline production storyboard fields to every frame on a node (in-place)."""
    frames = node.get("frames") or []
    story_frames = [f for f in frames if f.get("kind") == "story"]
    n_story = len(story_frames)
    hero_ids = _pick_hero_indices(story_frames, vcfg.get("hero_i2v_frames", "all"))
    prev_rm = None
    for fr in frames:
        # Preserve already LLM-enriched frame storyboards unless force=True
        if not force and fr.get("storyboard", {}).get("source") == "llm":
            vis = fr.get("storyboard", {}).get("visual") or {}
            if fr.get("kind") == "story":
                present_chars = (node.get("visual_context") or {}).get("characters") or []
                if "continuity_mode" not in vis:
                    vis["continuity_mode"] = _infer_continuity_mode(
                        fr, int(fr.get("index", 1)), max(1, n_story), has_npc=bool(present_chars)
                    )
                if "ref_mode" not in vis:
                    _, _, _, inferred_rm, _ = _pick_cinematic_shot(
                        fr, int(fr.get("index", 1)), max(1, n_story),
                        has_npc=bool(present_chars), prev_ref_mode=prev_rm,
                    )
                    vis["ref_mode"] = inferred_rm
                prev_rm = vis.get("ref_mode")
            continue
        sb = build_baseline_frame_storyboard(
            fr, node, bible, cfg, is_hero=(fr.get("index") in hero_ids),
            total_story_frames=n_story, prev_ref_mode=prev_rm,
        )
        fr["storyboard"] = sb
        if fr.get("kind") == "story":
            prev_rm = (sb.get("visual") or {}).get("ref_mode")
    return sorted(hero_ids)


def _cast_voices(bible):
    """Build deterministic voice roster for narrator + every bible character."""
    voices = {
        "narrator": {
            "role": "narrator",
            "speaking": True,
            "suggested_edge_voice": "en-US-ChristopherNeural",
            "notes": "deep, steady cinematic storyteller",
        }
    }
    npc_pool = [
        "en-GB-SoniaNeural",
        "en-GB-RyanNeural",
        "en-US-JennyNeural",
        "en-US-GuyNeural",
        "en-IE-EmilyNeural",
    ]
    idx = 0
    for ch in (bible or {}).get("characters", []):
        name = ch.get("name", "")
        if not name:
            continue
        is_mute = bool(re.search(r"\bmute\b", ch.get("role", ""), re.I))
        voices[name] = {
            "role": ch.get("role", ""),
            "speaking": not is_mute,
            "suggested_edge_voice": None if is_mute else npc_pool[idx % len(npc_pool)],
            "notes": "non-speaking (silent gestures only)" if is_mute else ch.get("wants", ""),
        }
        if not is_mute:
            idx += 1
    return voices


def _character_sheets(bible, imgs):
    """Build consistent visual character sheets for protagonist + every bible NPC."""
    style = (imgs.get("style") or "").strip()
    style_tail = f", {style}" if style else ""
    protag_app = (
        (imgs.get("character_card") or "").strip()
        or ((bible or {}).get("protagonist_appearance") or "").strip()
        or _fallback_protagonist_appearance(bible)
    )
    sheets = {
        "protagonist": {
            "role": (bible or {}).get("protagonist", ""),
            "appearance": protag_app,
            "sheet_prompt": (
                f"character design turnaround sheet, full body front and side silhouette, {protag_app}{style_tail}, clean plain neutral background, no text"
                if protag_app else ""
            ),
        }
    }
    for ch in (bible or {}).get("characters", []):
        name = ch.get("name", "")
        if not name:
            continue
        app = (ch.get("appearance") or "").strip() or (ch.get("role") or "").strip()
        sheets[name] = {
            "role": ch.get("role", ""),
            "appearance": app,
            "sheet_prompt": (
                f"character design turnaround sheet, full body front and side silhouette, {name}, {app}{style_tail}, clean plain neutral background, no text"
                if app else ""
            ),
        }
    return sheets


def _location_sheets(bible, imgs):
    """Build 1 reusable empty-set Master Location Anchor per bible place so every episode
    in the same location shares identical architecture, atmosphere, and palette."""
    style = (imgs.get("style") or "").strip()
    style_tail = f", {style}" if style else ""
    setting = _clean_prompt_fragment((bible or {}).get("setting", ""), 26)
    tone = _clean_prompt_fragment((bible or {}).get("tone", ""), 12)
    sheets = {}
    for pl in (bible or {}).get("places", []):
        name = (pl.get("name") or "").strip()
        if not name:
            continue
        desc = (pl.get("description") or "").strip()
        conn = (pl.get("connection") or "").strip()
        parts = [
            f"wide establishing background environment set of {name}",
            desc,
            f"visible path leading toward {conn}" if conn else "",
            f"world atmosphere: {setting}" if setting else "",
            f"mood: {tone}" if tone else "",
            "vertical 9:16 composition, empty environment background set, no characters, no people, no creatures, consistent lighting and landmark",
        ]
        prompt = ", ".join(p for p in parts if p) + f"{style_tail}, no text, no watermarks"
        sheets[name] = {
            "slug": _slug(name),
            "name": name,
            "description": desc,
            "connection": conn,
            "sheet_prompt": prompt,
        }
    return sheets


def _node_continuity(node, nodes):
    """Extract cross-episode branch & location transition links from the story graph."""
    parent_id = node.get("parent")
    cur_loc = (node.get("beat") or {}).get("location") or (node.get("visual_context") or {}).get("location", "")
    parent_node = nodes.get(parent_id) if parent_id else None
    parent_loc = (
        (parent_node.get("beat") or {}).get("location", "")
        if parent_node
        else (node.get("parent_location") or "")
    )
    parent_last_idx = None
    if parent_node:
        p_story = [f for f in (parent_node.get("frames") or []) if f.get("kind") == "story"]
        if p_story:
            parent_last_idx = p_story[-1].get("index")
    next_branches = []
    for ch in node.get("choices", []):
        tgt_id = ch.get("target")
        tgt_node = nodes.get(tgt_id) if tgt_id else None
        tgt_loc = (tgt_node.get("beat") or {}).get("location", "") if tgt_node else ""
        next_branches.append({
            "target": tgt_id,
            "label": ch.get("label", ""),
            "next_location": tgt_loc,
            "changes_location": bool(tgt_loc and cur_loc and tgt_loc.lower() != cur_loc.lower()),
        })
    return {
        "parent_id": parent_id,
        "parent_location": parent_loc,
        "location_slug": _slug(cur_loc),
        "via_choice": node.get("via", ""),
        "same_location_as_parent": bool(parent_loc and cur_loc and parent_loc.lower() == cur_loc.lower()),
        "parent_last_story_frame": parent_last_idx,
        "next_branches": next_branches,
        "scene_anchor": node.get("scene_anchor", ""),
    }


def build_storyboard_document(story, cfg, vcfg, force_restyle=False):
    """Assemble the complete standalone storyboard.json document from a story dict."""
    bible = story.get("bible") or {}
    imgs = (cfg or {}).get("images") or {}
    min_dur = float(vcfg.get("min_duration_sec", 62))
    max_dur = float(vcfg.get("max_duration_sec", 88))
    all_nodes = story.get("nodes") or {}

    shorts = {}
    for nid, node in all_nodes.items():
        if not node.get("frames"):
            continue
        hero_ids = attach_baseline_storyboard(node, bible, cfg, vcfg, force=force_restyle)
        est_dur = round(float(node.get("estimated_duration_sec") or node["frames"][-1].get("end_sec", 0)), 1)
        shorts[nid] = {
            "id": nid,
            "role": node.get("role"),
            "depth": node.get("depth"),
            "location": (node.get("beat") or {}).get("location", ""),
            "estimated_duration_sec": est_dur,
            "monetization_ok": min_dur <= est_dur <= max_dur,
            "i2v_frame_indices": hero_ids,
            "continuity": _node_continuity(node, all_nodes),
            "choices": node.get("choices", []),
            "visual_context": node.get("visual_context", {}),
            "frames": node.get("frames", []),
        }

    eff_char_card = (
        (imgs.get("character_card") or "").strip()
        or (bible.get("protagonist_appearance") or "").strip()
    )
    return {
        "premise": story.get("premise", ""),
        "video_spec": vcfg,
        "images_spec": {
            "style_name": imgs.get("style_name", "default"),
            "frames_per_node": imgs.get("frames_per_node", story.get("frames_per_node", 8)),
            "gen_size": imgs.get("gen_size", [768, 1344]),
            "final_size": imgs.get("final_size", [1080, 1920]),
            "character_card": eff_char_card,
            "style": imgs.get("style", ""),
            "negative_prompt": imgs.get("negative_prompt", ""),
            "motion_style": imgs.get("motion_style", ""),
            "pixel_crisp": bool(imgs.get("pixel_crisp", False)),
            "lora_repo": imgs.get("lora_repo", ""),
            "lora_weight": float(imgs.get("lora_weight", 0.85)),
        },
        "character_sheets": _character_sheets(bible, imgs),
        "location_sheets": _location_sheets(bible, imgs),
        "cast_voices": _cast_voices(bible),
        "shorts": shorts,
    }


def save_storyboard(cfg, story, vcfg, force_restyle=False):
    doc = build_storyboard_document(story, cfg, vcfg, force_restyle=force_restyle)
    out_dir = cfg["paths"]["out_dir"]
    os.makedirs(out_dir, exist_ok=True)
    path = os.path.join(out_dir, "storyboard.json")
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(doc, f, ensure_ascii=False, indent=2)
    os.replace(tmp, path)
    return path, doc


def enrich_node_with_llm(cfg, story, node, vcfg):
    """Upgrade a single node's frame storyboards with LLM visual/audio direction (1 JSON call)."""
    bible = story.get("bible") or {}
    frames = node.get("frames") or []
    story_frames = [f for f in frames if f.get("kind") == "story"]
    if not story_frames:
        return False

    hero_ids = _pick_hero_indices(story_frames, vcfg.get("hero_i2v_frames", "all"))
    imgs = (cfg or {}).get("images") or {}
    vctx = node.get("visual_context") or {}
    loc = vctx.get("location") or (node.get("beat") or {}).get("location", "")
    loc_desc = vctx.get("location_description", "")
    chars = vctx.get("characters") or (node.get("beat") or {}).get("characters", [])
    char_app_map = {c.get("name", ""): (c.get("appearance") or "").strip() for c in bible.get("characters", [])}
    chars_with_app = [f"{cn} ({char_app_map[cn]})" if char_app_map.get(cn) else cn for cn in chars]
    objs = list(dict.fromkeys((vctx.get("inventory") or []) + (vctx.get("objects") or []) + (vctx.get("gains") or [])))
    eff_char_card = (
        (imgs.get("character_card") or "").strip()
        or (bible.get("protagonist_appearance") or "").strip()
        or "first-person / over-the-shoulder protagonist perspective"
    )

    frames_lines = []
    for fr in story_frames:
        mode = "I2V HERO" if fr["index"] in hero_ids else "KEN BURNS"
        frames_lines.append(
            f"Frame {fr['index']} [{fr.get('beat_role', 'story').upper()} | {fr.get('duration_sec', 8)}s | {mode}]: {fr.get('text', '')}"
        )

    style_str = (imgs.get("style") or "").strip()
    motion_style_str = (imgs.get("motion_style") or "").strip()

    cont = _node_continuity(node, story.get("nodes") or {})
    if cont["parent_id"]:
        via_txt = cont["via_choice"] or "continuing immediately from previous episode"
        if cont["same_location_as_parent"]:
            parent_line = f"Direct continuation inside {loc} from {cont['parent_id']} after choosing: '{via_txt}'"
        else:
            parent_line = f"Arriving in {loc} from {cont['parent_location'] or cont['parent_id']} after choosing: '{via_txt}'"
    else:
        parent_line = f"Series Episode 1 (opening scene establishing {loc})"

    if cont["next_branches"]:
        b_parts = []
        for bi, nb in enumerate(cont["next_branches"], 1):
            dest = f" -> moves to {nb['next_location']}" if nb["changes_location"] else f" -> stays in {loc}"
            b_parts.append(f"Option {bi}: {nb['label']}{dest}")
        upcoming_line = " | ".join(b_parts)
    else:
        upcoming_line = f"Final episode ending ({node.get('role', 'final')})"

    user = render(
        load_prompt(cfg, "storyboard_page.md"),
        setting=bible.get("setting", ""),
        tone=bible.get("tone", "") or "cinematic suspense",
        style=style_str or "cinematic film still, expressive lighting, detailed textures",
        motion_style=motion_style_str or "subtle natural atmospheric motion, steady camera, no sudden cuts",
        character_card=eff_char_card,
        location=loc,
        location_description=loc_desc or loc,
        parent_transition_line=parent_line,
        upcoming_branches_line=upcoming_line,
        characters_line="; ".join(chars_with_app) or "none (protagonist alone)",
        objects_line=", ".join(objs) or "none",
        n_story_frames=len(story_frames),
        frames_block="\n".join(frames_lines),
    )

    system = "You are a precise cinematic director for vertical 9:16 interactive animated mini-series Shorts. Return strictly valid JSON."
    min_tokens = max(2400, len(story_frames) * 320)
    plan = chat_json(
        cfg,
        system,
        user,
        ShortDirectorPlan,
        num_predict=max(int((cfg.get("options") or {}).get("num_predict", 0)), min_tokens),
        temperature=0.45,
        think=False,
    )

    if (plan.scene_anchor or "").strip():
        node["scene_anchor"] = plan.scene_anchor.strip()

    by_idx = {fd.index: fd for fd in plan.frames}
    bible_chars = bible.get("characters", [])
    style_anchor = style_str.split(",")[0].strip().lower() if style_str else ""
    motion_anchor = motion_style_str.split(",")[0].strip().lower() if motion_style_str else ""
    n_story = len(story_frames)
    prev_rm = None
    for fr in story_frames:
        base = build_baseline_frame_storyboard(
            fr, node, bible, cfg, is_hero=(fr["index"] in hero_ids),
            total_story_frames=n_story, prev_ref_mode=prev_rm,
        )
        fd = by_idx.get(fr["index"])
        if fd:
            is_hero = fr["index"] in hero_ids
            img_p = (fd.image_prompt or "").strip().rstrip(".")
            if "9:16" not in img_p.lower():
                img_p = f"{img_p}, vertical 9:16 composition, upper-middle centered"
            if style_str and style_anchor and style_anchor not in img_p.lower():
                img_p = f"{img_p}, {style_str}"
            if "no text" not in img_p.lower():
                img_p = f"{img_p}, no text, no watermarks"
            mot_p = (fd.motion_prompt or "").strip()
            cm = (fd.continuity_mode or "").strip().lower()
            if cm not in VALID_CONTINUITY_MODES:
                cm = base["visual"]["continuity_mode"]
            base["voiceover"]["delivery"] = fd.delivery
            base["voiceover"]["segments"] = parse_voiceover_segments(
                fr.get("text", ""), fd.delivery, chars, bible_chars
            )
            base["audio"]["ambience"] = plan.ambience
            base["audio"]["music_mood"] = fd.music_mood
            base["audio"]["sfx"] = fd.sfx or base["audio"]["sfx"]
            base["visual"]["continuity_mode"] = cm
            base["visual"]["shot_type"] = fd.shot_type
            base["visual"]["camera_move"] = fd.camera_move
            base["visual"]["image_prompt"] = img_p
            base["visual"]["motion_prompt"] = mot_p if is_hero else f"FFmpeg 2.5D Ken Burns: {fd.camera_move}"
            base["source"] = "llm"
        fr["storyboard"] = base
        prev_rm = (base.get("visual") or {}).get("ref_mode")

    # Ensure card frame also shares the LLM ambience
    for fr in frames:
        if fr.get("kind") != "story":
            base = build_baseline_frame_storyboard(fr, node, bible, cfg, is_hero=False)
            base["audio"]["ambience"] = plan.ambience
            fr["storyboard"] = base
    return True


def main():
    from write_story import export_md, save as save_story, story_path, video_spec

    ap = argparse.ArgumentParser(description="Build or LLM-enrich production storyboard.json from story.json")
    ap.add_argument("--config")
    ap.add_argument("--story", help="Path to story YAML/JSON file (e.g. stories/akrum.yaml)")
    ap.add_argument("--out-name", help="Story folder name under out/ (e.g. akrum)")
    ap.add_argument("--version", help="Specific version folder (e.g. v3 or 3; default: latest)")
    ap.add_argument("--plan", help="Explicit path to plan.json (uses story.json alongside it)")
    ap.add_argument("--style-file", help="Path to modular visual style YAML/JSON (e.g. styles/dark_cyberpunk_pixel.yaml)")
    ap.add_argument("--enrich", action="store_true", help="Use LLM to craft bespoke FLUX/I2V/SFX prompts (1 JSON call/Short)")
    ap.add_argument("--node", nargs="+", help="Process only specific node id(s), e.g. n001")
    ap.add_argument("--limit", type=int, default=0, help="Process at most N Shorts when enriching")
    ap.add_argument("--resplit-shots", action="store_true", help="Re-segment episodes into crisp ~4.5-5.5s cartoon shots (1:1 with 5s I2V clips, zero ping-pong)")
    ap.add_argument("--target-shot-sec", type=float, default=5.0, help="Target duration per story shot when --resplit-shots is set (default: 5.0s)")
    ap.add_argument("--force", action="store_true", help="Re-apply style / re-enrich already directed nodes")
    args = ap.parse_args()

    cfg = load_config(args.config)
    style_name = apply_style_file(cfg, style_file=args.style_file, story_file=args.story)
    if style_name:
        print(f"Applying style preset: {style_name}", flush=True)
    _, out_dir = resolve_story_output(
        cfg,
        story_file=args.story,
        out_name=args.out_name,
        version=args.version,
        plan_override=args.plan,
    )
    cfg["paths"]["out_dir"] = out_dir
    sp = story_path(cfg)
    if not os.path.exists(sp):
        sys.exit(f"Story file not found: {sp}. Run src/write_story.py first.")

    with open(sp, encoding="utf-8") as f:
        story = json.load(f)

    vcfg = video_spec(cfg)
    nodes = story.get("nodes") or {}

    if args.resplit_shots:
        target_nodes = [nodes[nid] for nid in args.node] if args.node else list(nodes.values())
        resplit_cnt = 0
        for node in target_nodes:
            if resplit_node_shots(node, vcfg, target_shot_sec=args.target_shot_sec):
                resplit_cnt += 1
        print(f"Re-segmented {resplit_cnt} episode(s) into ~{args.target_shot_sec:.1f}s cinematic shots.", flush=True)

    if args.enrich:
        if args.node:
            unknown = [nid for nid in args.node if nid not in nodes]
            if unknown:
                sys.exit(f"Unknown node id(s): {', '.join(unknown)}")
            todo = [nodes[nid] for nid in args.node]
        else:
            todo = [
                n for n in nodes.values()
                if n.get("frames") and (
                    args.force or not any(
                        fr.get("storyboard", {}).get("source") == "llm"
                        for fr in n["frames"] if fr.get("kind") == "story"
                    )
                )
            ]
        if args.limit and args.limit > 0:
            todo = todo[:args.limit]
        for i, node in enumerate(todo, 1):
            t0 = time.time()
            print(f"[{i}/{len(todo)}] directing {node['id']} ({len(node['frames'])} frames)...", flush=True)
            last_err = None
            for attempt in range(1, 4):
                try:
                    enrich_node_with_llm(cfg, story, node, vcfg)
                    last_err = None
                    break
                except Exception as e:
                    last_err = e
                    print(f"  [retry {attempt}/3] {node['id']} error: {e}", flush=True)
                    if attempt < 3:
                        time.sleep(5)
            if last_err is not None:
                raise last_err
            save_story(cfg, story)
            save_storyboard(cfg, story, vcfg)
            print(f"  done in {time.time() - t0:.1f}s", flush=True)

    sb_path, doc = save_storyboard(
        cfg, story, vcfg,
        force_restyle=(bool(style_name) or args.force) and not args.enrich,
    )
    save_story(cfg, story)
    export_md(cfg, story)
    total_shorts = len(doc["shorts"])
    ok_monet = sum(1 for s in doc["shorts"].values() if s["monetization_ok"])
    print(f"Saved storyboard: {sb_path} ({total_shorts} Shorts, {ok_monet}/{total_shorts} inside {vcfg['min_duration_sec']}-{vcfg['max_duration_sec']}s monetization window)")


if __name__ == "__main__":
    main()
