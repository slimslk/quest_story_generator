import argparse
import json
import os
import re
import sys
import time

from pydantic import BaseModel, Field

from gen_node import load_prompt, render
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


class FrameDirection(BaseModel):
    index: int
    shot_type: str
    camera_move: str
    delivery: str
    music_mood: str
    sfx: list[str] = Field(default_factory=list)
    image_prompt: str
    motion_prompt: str


class ShortDirectorPlan(BaseModel):
    ambience: str
    frames: list[FrameDirection]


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


def _clean_prompt_fragment(text, max_words=32):
    s = re.sub(r"\s+", " ", (text or "").strip())
    words = s.split()
    if len(words) > max_words:
        s = " ".join(words[:max_words]).rstrip(",;:")
    return s


def build_baseline_frame_storyboard(frame, node, bible, cfg, is_hero=False):
    """Build a deterministic, production-ready voiceover + audio + visual storyboard for one frame."""
    imgs = (cfg or {}).get("images") or {}
    style = (imgs.get("style") or "").strip()
    neg_prompt = (imgs.get("negative_prompt") or "").strip()
    motion_style = (imgs.get("motion_style") or "").strip()
    char_card = (
        (imgs.get("character_card") or "").strip()
        or ((bible or {}).get("protagonist_appearance") or "").strip()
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
    shot_type, cam_move, delivery = BEAT_SHOT_DEFAULTS.get(
        brole, ("medium shot", "slow push-in", "steady, immersive")
    )
    music_mood = BEAT_MUSIC_DEFAULTS.get(brole, "subtle cinematic tension bed")
    ambience = _baseline_ambience(loc, loc_desc, setting)

    if frame["kind"] == "story":
        ftext = frame.get("text", "")
        vo_segs = parse_voiceover_segments(ftext, delivery, present_chars, bible_chars)
        sfx = _extract_baseline_sfx(ftext, limit=2)
        anim_mode = "i2v" if is_hero else "ken_burns"

        prompt_parts = [
            f"{shot_type}, vertical 9:16 composition",
            f"location: {loc} ({_clean_prompt_fragment(loc_desc, 20)})" if loc_desc else f"location: {loc}",
            f"action: {_clean_prompt_fragment(ftext, 28)}",
        ]
        if present_chars:
            c_descs = [
                f"{cn} ({char_app_map[cn]})" if char_app_map.get(cn) else cn
                for cn in present_chars
            ]
            prompt_parts.append(f"characters visible: {'; '.join(c_descs)}")
        if char_card:
            prompt_parts.append(f"protagonist: {char_card}")
        prompt_parts.append(f"mood: {_clean_prompt_fragment(tone, 14)}")
        if style:
            prompt_parts.append(style)
        else:
            prompt_parts.append("cinematic film still, moody volumetric lighting, detailed textures, shallow depth of field")
        prompt_parts.append("main subject framed in upper-middle center, clean uncluttered lower third, no text, no watermarks")
        image_prompt = ", ".join(p for p in prompt_parts if p)

        if anim_mode == "i2v":
            m_tail = f" {motion_style}." if motion_style else " Subtle natural atmospheric motion (drifting dust, shifting light, restrained physical movement), steady camera, no sudden cuts."
            motion_prompt = f"{cam_move.capitalize()} through {loc}.{m_tail}"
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
    hero_ids = _pick_hero_indices(story_frames, vcfg.get("hero_i2v_frames", "all"))
    for fr in frames:
        # Preserve already LLM-enriched frame storyboards unless force=True
        if not force and fr.get("storyboard", {}).get("source") == "llm":
            continue
        fr["storyboard"] = build_baseline_frame_storyboard(
            fr, node, bible, cfg, is_hero=(fr.get("index") in hero_ids)
        )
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
    )
    sheets = {
        "protagonist": {
            "role": (bible or {}).get("protagonist", ""),
            "appearance": protag_app,
            "sheet_prompt": (
                f"character design turnaround sheet, full body front and side silhouette, {protag_app}{style_tail}, clean neutral dark background, no text"
                if protag_app else ""
            ),
        }
    }
    for ch in (bible or {}).get("characters", []):
        name = ch.get("name", "")
        if not name:
            continue
        app = (ch.get("appearance") or "").strip()
        sheets[name] = {
            "role": ch.get("role", ""),
            "appearance": app,
            "sheet_prompt": (
                f"character design turnaround sheet, full body front and side silhouette, {name}, {app}{style_tail}, clean neutral dark background, no text"
                if app else ""
            ),
        }
    return sheets


def build_storyboard_document(story, cfg, vcfg, force_restyle=False):
    """Assemble the complete standalone storyboard.json document from a story dict."""
    bible = story.get("bible") or {}
    imgs = (cfg or {}).get("images") or {}
    min_dur = float(vcfg.get("min_duration_sec", 62))
    max_dur = float(vcfg.get("max_duration_sec", 88))

    shorts = {}
    for nid, node in story.get("nodes", {}).items():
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

    user = render(
        load_prompt(cfg, "storyboard_page.md"),
        setting=bible.get("setting", ""),
        tone=bible.get("tone", "") or "cinematic suspense",
        style=style_str or "cinematic realistic dark thriller, moody volumetric lighting, 35mm film grain",
        motion_style=motion_style_str or "subtle natural atmospheric motion, steady camera, no sudden cuts",
        character_card=eff_char_card,
        location=loc,
        location_description=loc_desc or loc,
        characters_line="; ".join(chars_with_app) or "none (protagonist alone)",
        objects_line=", ".join(objs) or "none",
        n_story_frames=len(story_frames),
        frames_block="\n".join(frames_lines),
    )

    system = "You are a precise cinematic director for vertical 9:16 interactive Short videos. Return strictly valid JSON."
    plan = chat_json(
        cfg,
        system,
        user,
        ShortDirectorPlan,
        num_predict=max(int((cfg.get("options") or {}).get("num_predict", 0)), 2400),
        temperature=0.45,
        think=False,
    )

    by_idx = {fd.index: fd for fd in plan.frames}
    bible_chars = bible.get("characters", [])
    style_anchor = style_str.split(",")[0].strip().lower() if style_str else ""
    motion_anchor = motion_style_str.split(",")[0].strip().lower() if motion_style_str else ""
    for fr in story_frames:
        base = build_baseline_frame_storyboard(fr, node, bible, cfg, is_hero=(fr["index"] in hero_ids))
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
            if is_hero and motion_style_str and motion_anchor and motion_anchor not in mot_p.lower():
                mot_p = f"{mot_p.rstrip('.')}. {motion_style_str}."
            base["voiceover"]["delivery"] = fd.delivery
            base["voiceover"]["segments"] = parse_voiceover_segments(
                fr.get("text", ""), fd.delivery, chars, bible_chars
            )
            base["audio"]["ambience"] = plan.ambience
            base["audio"]["music_mood"] = fd.music_mood
            base["audio"]["sfx"] = fd.sfx or base["audio"]["sfx"]
            base["visual"]["shot_type"] = fd.shot_type
            base["visual"]["camera_move"] = fd.camera_move
            base["visual"]["image_prompt"] = img_p
            base["visual"]["motion_prompt"] = mot_p if is_hero else f"FFmpeg 2.5D Ken Burns: {fd.camera_move}"
            base["source"] = "llm"
        fr["storyboard"] = base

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
        force_restyle=(bool(args.style_file) or args.force) and not args.enrich,
    )
    save_story(cfg, story)
    export_md(cfg, story)
    total_shorts = len(doc["shorts"])
    ok_monet = sum(1 for s in doc["shorts"].values() if s["monetization_ok"])
    print(f"Saved storyboard: {sb_path} ({total_shorts} Shorts, {ok_monet}/{total_shorts} inside {vcfg['min_duration_sec']}-{vcfg['max_duration_sec']}s monetization window)")


if __name__ == "__main__":
    main()
