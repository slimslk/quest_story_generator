import argparse
import json
import os
import re
import subprocess
import sys
import tempfile
import textwrap
import time

from PIL import Image, ImageDraw, ImageFont

from llm import load_config
from make_audio import _group_subtitle_chunks, probe_duration
from story_paths import apply_style_file, resolve_story_output
from write_story import video_spec


FONT_CANDIDATES_BOLD = [
    "/System/Library/Fonts/Supplemental/Arial Bold.ttf",
    "/System/Library/Fonts/HelveticaNeue.ttc",
    "/System/Library/Fonts/Supplemental/Impact.ttf",
    "/System/Library/Fonts/Menlo.ttc",
    "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
]
FONT_CANDIDATES_REG = [
    "/System/Library/Fonts/Supplemental/Arial.ttf",
    "/System/Library/Fonts/HelveticaNeue.ttc",
    "/System/Library/Fonts/Menlo.ttc",
    "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
]


def _run(cmd, desc="ffmpeg"):
    proc = subprocess.run(cmd, capture_output=True, text=True)
    if proc.returncode != 0:
        raise RuntimeError(f"{desc} failed (rc={proc.returncode}):\n{proc.stderr.strip()}")
    return proc


def _load_font(size, bold=True):
    pool = FONT_CANDIDATES_BOLD if bold else FONT_CANDIDATES_REG
    for path in pool:
        if os.path.exists(path):
            try:
                return ImageFont.truetype(path, size=size)
            except Exception:
                continue
    return ImageFont.load_default()


def _parse_hex_rgba(hex_str, alpha=255):
    s = (hex_str or "#FFFFFF").strip().lstrip("#")
    if len(s) == 6:
        return (int(s[0:2], 16), int(s[2:4], 16), int(s[4:6], 16), alpha)
    return (255, 255, 255, alpha)


def _render_placeholder_frame(frame, node_doc, res, path, style_name="default", theme=None):
    """Generate a styled grid preview frame locally (0 CU layout check)."""
    w, h = int(res[0]), int(res[1])
    theme = theme or {}
    img = Image.new("RGB", (w, h), (14, 16, 22))
    draw = ImageDraw.Draw(img)

    # Subtle layout grid & theme accent bars
    grid = 32
    for x in range(0, w, grid):
        draw.line([(x, 0), (x, h)], fill=(24, 30, 42), width=1)
    for y in range(0, h, grid):
        draw.line([(0, y), (w, y)], fill=(24, 30, 42), width=1)

    c1 = _parse_hex_rgba(theme.get("title_color", "#00E5FF"), 255)[:3]
    c2 = _parse_hex_rgba(theme.get("accent_color", "#FF2E63"), 255)[:3]
    text_rgb = _parse_hex_rgba(theme.get("text_color", "#F2F7FF"), 255)[:3]
    accent = c1 if frame["index"] % 2 == 1 else c2
    draw.rectangle([60, 260, w - 140, 268], fill=accent)
    draw.rectangle([60, 1180, w - 140, 1186], fill=c1)

    f_tag = _load_font(44, bold=True)
    f_loc = _load_font(54, bold=True)
    f_body = _load_font(34, bold=False)
    f_small = _load_font(28, bold=False)

    sb = frame.get("storyboard") or {}
    vis = sb.get("visual") or {}
    mode = (vis.get("animation_mode") or "i2v").upper()
    role = (frame.get("beat_role") or "story").upper()
    loc = node_doc.get("location") or ""

    draw.text((90, 310), f"FRAME {frame['index']}  |  {role}  |  {mode}", font=f_tag, fill=accent)
    draw.text((90, 385), loc.upper()[:34], font=f_loc, fill=text_rgb)
    draw.text((90, 460), f"STYLE: {style_name}", font=f_small, fill=(165, 180, 195))

    shot_txt = f"SHOT: {vis.get('shot_type', '')} ({vis.get('camera_move', '')})"
    y = 540
    for line in textwrap.wrap(shot_txt, width=38):
        draw.text((90, y), line, font=f_body, fill=c1)
        y += 44

    y += 25
    prompt_preview = (vis.get("image_prompt") or frame.get("text") or "")[:240]
    for line in textwrap.wrap(prompt_preview, width=42)[:8]:
        draw.text((90, y), line, font=f_small, fill=(185, 198, 215))
        y += 38

    # Safe zone guide corners (faint preview marker)
    draw.rectangle([80, 250, w - 150, h - 420], outline=(40, 90, 120), width=2)
    img.save(path)


def _render_choice_or_ending_overlay(frame, node_doc, res, safe_zone, theme, path):
    """Render a crisp transparent RGBA Choice/Ending Card strictly inside safe_zone_px."""
    w, h = int(res[0]), int(res[1])
    sz_top = int(safe_zone.get("top", 250))
    sz_bot = int(safe_zone.get("bottom", 420))
    sz_left = int(safe_zone.get("left", 80))
    sz_right = int(safe_zone.get("right", 150))

    img = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    draw = ImageDraw.Draw(img)

    # Full-frame dark tint so choice text always pops cleanly over dimmed last frame
    draw.rectangle([0, 0, w, h], fill=(6, 10, 18, 155))

    x0 = sz_left + 10
    x1 = w - sz_right - 10
    box_w = x1 - x0

    title_col = _parse_hex_rgba(theme.get("title_color", "#00E5FF"), 255)
    text_col = _parse_hex_rgba(theme.get("text_color", "#F2F7FF"), 255)
    accent_col = _parse_hex_rgba(theme.get("accent_color", "#FF2E63"), 255)

    f_head = _load_font(62, bold=True)
    f_badge = _load_font(38, bold=True)
    f_opt = _load_font(42, bold=True)
    f_hint = _load_font(32, bold=False)

    if frame.get("kind") == "choice":
        choices = frame.get("choices") or [c.get("label", "") for c in node_doc.get("choices", [])]
        y = sz_top + 90
        draw.text((x0 + 10, y), "WHAT DO YOU DO?", font=f_head, fill=title_col, stroke_width=3, stroke_fill=(0, 0, 0, 255))
        y += 110

        for idx, ch_txt in enumerate(choices[:2], 1):
            border = title_col if idx == 1 else accent_col
            wrapped = textwrap.wrap(ch_txt, width=26)[:4]
            card_h = 84 + len(wrapped) * 52 + 28
            # Double-bordered themed card box
            draw.rectangle([x0, y, x1, y + card_h], fill=(10, 16, 28, 228), outline=border, width=5)
            draw.rectangle([x0 + 8, y + 8, x1 - 8, y + card_h - 8], outline=(border[0], border[1], border[2], 90), width=2)
            draw.text((x0 + 28, y + 22), f"OPTION {idx}", font=f_badge, fill=border)
            ty = y + 76
            for line in wrapped:
                draw.text((x0 + 28, ty), line, font=f_opt, fill=text_col, stroke_width=2, stroke_fill=(0, 0, 0, 255))
                ty += 52
            y += card_h + 44

        draw.text(
            (x0 + 10, min(y + 10, h - sz_bot - 60)),
            "Comment 1 or 2  |  Next part on profile",
            font=f_hint,
            fill=(180, 210, 230, 230),
            stroke_width=2,
            stroke_fill=(0, 0, 0, 255),
        )
    else:
        end_role = frame.get("role", node_doc.get("role", "final"))
        headline = "DEAD END" if end_role == "bad" else "THE END"
        h_col = accent_col if end_role == "bad" else title_col
        cy = (sz_top + (h - sz_bot)) // 2 - 120
        draw.rectangle([x0, cy, x1, cy + 250], fill=(10, 14, 24, 232), outline=h_col, width=6)
        draw.text((x0 + 40, cy + 48), headline, font=_load_font(82, bold=True), fill=h_col, stroke_width=4, stroke_fill=(0, 0, 0, 255))
        sub = "Try another path in the comments." if end_role == "bad" else "Which choice would you make?"
        draw.text((x0 + 40, cy + 160), sub, font=f_hint, fill=text_col)

    img.save(path)


def _render_caption_png(words, res, safe_zone, path, active_idx=None, accent_hex="#00E5FF"):
    """Render a crisp 3-4 word Shorts caption PNG strictly inside safe_zone_px."""
    w, h = int(res[0]), int(res[1])
    sz_bot = int(safe_zone.get("bottom", 420))
    sz_left = int(safe_zone.get("left", 80))
    sz_right = int(safe_zone.get("right", 150))

    img = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    if not words:
        img.save(path)
        return

    draw = ImageDraw.Draw(img)
    font = _load_font(64, bold=True)
    accent = _parse_hex_rgba(accent_hex, 255)
    white = (255, 255, 255, 255)
    black = (0, 0, 0, 255)

    text = " ".join(words).upper()
    max_w = w - sz_left - sz_right - 20

    # Wrap into at most 2 lines if wider than safe box
    lines = []
    cur = []
    for wd in words:
        cand = " ".join(cur + [wd]).upper()
        bbox = draw.textbbox((0, 0), cand, font=font, stroke_width=6)
        if cur and (bbox[2] - bbox[0]) > max_w:
            lines.append(cur)
            cur = [wd]
        else:
            cur.append(wd)
    if cur:
        lines.append(cur)

    line_h = 78
    total_h = len(lines) * line_h
    center_x = sz_left + (w - sz_left - sz_right) // 2
    base_y = h - sz_bot - total_h - 46

    word_idx = 0
    for li, lwords in enumerate(lines):
        full_line = " ".join(lwords).upper()
        lb = draw.textbbox((0, 0), full_line, font=font, stroke_width=6)
        lw = lb[2] - lb[0]
        x = center_x - lw // 2
        y = base_y + li * line_h

        # Dark semi-transparent pill behind caption for crisp readability on any frame
        pad_x, pad_y = 20, 8
        draw.rectangle(
            [x - pad_x, y - pad_y, x + lw + pad_x, y + 66 + pad_y],
            fill=(6, 10, 18, 150),
        )

        for wi, wd in enumerate(lwords):
            tok = wd.upper()
            col = accent if (active_idx is not None and word_idx == active_idx) else white
            draw.text((x, y), tok, font=font, fill=col, stroke_width=6, stroke_fill=black)
            tb = draw.textbbox((0, 0), tok + " ", font=font, stroke_width=6)
            x += (tb[2] - tb[0])
            word_idx += 1

    img.save(path)


def _build_subtitle_track_concat(word_events, total_dur, res, safe_zone, theme, tmpd):
    """Build an FFmpeg concat manifest of transparent caption PNGs with exact timestamps."""
    blank_png = os.path.join(tmpd, "cap_blank.png")
    _render_caption_png([], res, safe_zone, blank_png)

    chunks = _group_subtitle_chunks(word_events, max_words=4, max_chars=24, gap_break=0.50)
    accent = theme.get("title_color", "#00E5FF")
    entries = []
    cursor = 0.0
    cap_i = 0

    for grp in chunks:
        c_start = max(cursor, float(grp[0]["start"]))
        if c_start - cursor > 0.03:
            entries.append((blank_png, c_start - cursor))
            cursor = c_start

        words = [w["word"] for w in grp]
        for wi, wev in enumerate(grp):
            w_start = max(cursor, float(wev["start"]))
            if w_start - cursor > 0.02:
                entries.append((blank_png if wi == 0 else entries[-1][0], w_start - cursor))
                cursor = w_start
            next_start = float(grp[wi + 1]["start"]) if wi + 1 < len(grp) else max(float(wev["end"]), w_start + 0.18)
            dur = max(0.05, next_start - cursor)
            cap_i += 1
            png_p = os.path.join(tmpd, f"cap_{cap_i:04d}.png")
            _render_caption_png(words, res, safe_zone, png_p, active_idx=wi, accent_hex=accent)
            entries.append((png_p, dur))
            cursor += dur

    if total_dur - cursor > 0.03:
        entries.append((blank_png, total_dur - cursor))

    manifest = os.path.join(tmpd, "subs_concat.txt")
    with open(manifest, "w", encoding="utf-8") as f:
        for p, d in entries:
            f.write(f"file '{p}'\n")
            f.write(f"duration {d:.4f}\n")
        # Repeat last frame per FFmpeg concat demuxer spec
        if entries:
            f.write(f"file '{entries[-1][0]}'\n")
    return manifest


def _conform_video_clip(in_mp4, out_mp4, target_dur, res, fps, pixel_crisp=False, clip_extend="slow"):
    """Conform an I2V clip to exact WxH @ fps and target_dur.
    Default clip_extend='slow' keeps motion strictly forward (never reverses rain/walking):
    uses gentle forward slow-motion up to 1.45x and holds the final frame if any tail remains."""
    w, h = int(res[0]), int(res[1])
    src_dur = max(0.2, probe_duration(in_mp4))
    scale_flags = "neighbor" if pixel_crisp else "lanczos"
    scale_f = (
        f"scale={w}:{h}:force_original_aspect_ratio=increase:flags={scale_flags},"
        f"crop={w}:{h},fps={fps},format=yuv420p"
    )

    if src_dur >= target_dur - 0.05:
        _run(
            [
                "ffmpeg", "-y", "-v", "error",
                "-i", in_mp4,
                "-t", f"{target_dur:.3f}",
                "-vf", scale_f,
                "-an", "-c:v", "libx264", "-preset", "fast", "-crf", "18",
                out_mp4,
            ],
            desc=f"conform video {in_mp4}",
        )
        return

    if clip_extend == "pingpong":
        # Legacy seamless forward+reverse ping-pong loop (only when explicitly requested)
        flt = (
            f"[0:v]{scale_f},split=2[fwd][rev_in];"
            f"[rev_in]reverse[rev];"
            f"[fwd][rev]concat=n=2:v=1:a=0[pp]"
        )
        pp_mp4 = out_mp4 + ".pp.mp4"
        _run(
            [
                "ffmpeg", "-y", "-v", "error",
                "-i", in_mp4,
                "-filter_complex", flt,
                "-map", "[pp]",
                "-an", "-c:v", "libx264", "-preset", "fast", "-crf", "18",
                pp_mp4,
            ],
            desc=f"ping-pong extend {in_mp4}",
        )
        _run(
            [
                "ffmpeg", "-y", "-v", "error",
                "-stream_loop", "-1",
                "-i", pp_mp4,
                "-t", f"{target_dur:.3f}",
                "-an", "-c:v", "libx264", "-preset", "fast", "-crf", "18",
                out_mp4,
            ],
            desc=f"trim extended clip {in_mp4}",
        )
        return

    # Forward-only slow-motion (capped at 1.45x so motion stays natural; any remaining tail uses tpad clone)
    ratio = target_dur / src_dur
    slow_factor = min(1.45, max(1.0, ratio))
    stretched_dur = src_dur * slow_factor
    extra_pad = max(0.0, target_dur - stretched_dur + 0.15)
    vf_parts = [
        f"setpts={slow_factor:.4f}*PTS",
        f"scale={w}:{h}:force_original_aspect_ratio=increase:flags={scale_flags}",
        f"crop={w}:{h}",
        f"fps={fps}",
    ]
    if extra_pad > 0.02:
        vf_parts.append(f"tpad=stop_mode=clone:stop_duration={extra_pad:.3f}")
    vf_parts.append("format=yuv420p")
    _run(
        [
            "ffmpeg", "-y", "-v", "error",
            "-i", in_mp4,
            "-t", f"{target_dur:.3f}",
            "-vf", ",".join(vf_parts),
            "-an", "-c:v", "libx264", "-preset", "fast", "-crf", "18",
            out_mp4,
        ],
        desc=f"forward-extend video {in_mp4}",
    )


def _animate_still_image(in_png, out_mp4, target_dur, res, fps, camera_move="slow push-in", pixel_crisp=False):
    """Turn a keyframe PNG into a smooth 2.5D Ken Burns clip of exact target_dur."""
    w, h = int(res[0]), int(res[1])
    total_frames = max(2, int(round(target_dur * fps)))
    scale_flags = "neighbor" if pixel_crisp else "lanczos"

    if pixel_crisp:
        # Crisp gentle 4% push-in without mushy pixel blur
        vf = (
            f"scale={w}:{h}:force_original_aspect_ratio=increase:flags={scale_flags},"
            f"crop={w}:{h},"
            f"zoompan=z='1+0.04*on/{total_frames}':"
            f"x='iw/2-(iw/zoom/2)':y='ih/2-(ih/zoom/2)':"
            f"d={total_frames}:s={w}x{h}:fps={fps},format=yuv420p"
        )
    else:
        mv = (camera_move or "").lower()
        if "pull" in mv:
            z_expr = f"1.06-0.06*on/{total_frames}"
        else:
            z_expr = f"1.00+0.06*on/{total_frames}"
        vf = (
            f"scale={w}:{h}:force_original_aspect_ratio=increase:flags=lanczos,"
            f"crop={w}:{h},"
            f"zoompan=z='{z_expr}':"
            f"x='iw/2-(iw/zoom/2)':y='ih/2-(ih/zoom/2)':"
            f"d={total_frames}:s={w}x{h}:fps={fps},format=yuv420p"
        )

    _run(
        [
            "ffmpeg", "-y", "-v", "error",
            "-loop", "1", "-i", in_png,
            "-vf", vf,
            "-t", f"{target_dur:.3f}",
            "-an", "-c:v", "libx264", "-preset", "fast", "-crf", "18",
            out_mp4,
        ],
        desc=f"ken burns {in_png}",
    )


def _extract_last_frame(in_mp4, out_png):
    _run(
        [
            "ffmpeg", "-y", "-v", "error",
            "-sseof", "-0.1",
            "-i", in_mp4,
            "-frames:v", "1",
            out_png,
        ],
        desc="extract last frame for card",
    )


def _render_card_clip(bg_png, overlay_png, out_mp4, target_dur, res, fps):
    """Blur last frame and overlay the Safe-Zone Choice/Ending Card."""
    w, h = int(res[0]), int(res[1])
    flt = (
        f"[0:v]scale={w}:{h}:force_original_aspect_ratio=increase,crop={w}:{h},"
        f"gblur=sigma=12,fps={fps}[bg];"
        f"[bg][1:v]overlay=0:0,format=yuv420p[out]"
    )
    _run(
        [
            "ffmpeg", "-y", "-v", "error",
            "-loop", "1", "-i", bg_png,
            "-loop", "1", "-i", overlay_png,
            "-filter_complex", flt,
            "-map", "[out]",
            "-t", f"{target_dur:.3f}",
            "-an", "-c:v", "libx264", "-preset", "fast", "-crf", "18",
            out_mp4,
        ],
        desc="render choice/ending card clip",
    )


def assemble_short_video(out_dir, nid, sb_doc, vcfg, *,
                         media_dir=None, dry_audio=False,
                         preview_placeholders=False, burn_subtitles=True,
                         clip_extend="slow"):
    shorts = sb_doc.get("shorts") or {}
    if nid not in shorts:
        raise ValueError(f"Short '{nid}' not found in storyboard.json")
    sdoc = shorts[nid]
    imgs_spec = sb_doc.get("images_spec") or {}
    res = vcfg.get("resolution", [1080, 1920])
    fps = int(vcfg.get("fps", 30))
    safe_zone = vcfg.get("safe_zone_px", {"top": 250, "bottom": 420, "left": 80, "right": 150})
    theme = vcfg.get("card_theme") or {}
    pixel_crisp = bool(imgs_spec.get("pixel_crisp", False))
    style_name = imgs_spec.get("style_name", "default")

    audio_dir = os.path.join(out_dir, "audio")
    timing_path = os.path.join(audio_dir, f"{nid}.timing.json")
    if not os.path.exists(timing_path):
        raise FileNotFoundError(
            f"Audio timing file not found: {timing_path}. Run src/make_audio.py --node {nid} first."
        )
    with open(timing_path, encoding="utf-8") as f:
        timing = json.load(f)

    mix_p = os.path.join(audio_dir, f"{nid}_mix.mp3")
    voice_p = os.path.join(audio_dir, f"{nid}_voice.mp3")
    audio_path = voice_p if (dry_audio or not os.path.exists(mix_p)) else mix_p
    if not os.path.exists(audio_path):
        raise FileNotFoundError(f"Audio track not found: {audio_path}")

    node_media_dir = media_dir or os.path.join(out_dir, "media", nid)
    out_shorts_dir = os.path.join(out_dir, "shorts")
    os.makedirs(out_shorts_dir, exist_ok=True)
    out_mp4 = os.path.join(out_shorts_dir, f"{nid}.mp4")

    timing_by_idx = {ft["index"]: ft for ft in timing.get("frames", [])}
    total_dur = float(timing.get("actual_duration_sec") or probe_duration(audio_path))

    with tempfile.TemporaryDirectory() as tmpd:
        clip_paths = []
        last_story_clip = None

        # Pre-roll padding matching audio lead-in if Frame 1 starts slightly after 0.0
        frames = sdoc.get("frames", [])
        story_frames = [fr for fr in frames if fr.get("kind") == "story"]
        card_frames = [fr for fr in frames if fr.get("kind") != "story"]

        for fi, fr in enumerate(story_frames):
            idx = fr["index"]
            ft = timing_by_idx.get(idx)
            if fi == 0 and ft:
                # Include tiny 0.25s lead-in on Frame 1 so video starts seamlessly at t=0.0
                dur = float(ft["end_sec"])
            elif ft:
                dur = max(0.5, float(ft["duration_sec"]))
            else:
                dur = max(1.0, float(fr.get("duration_sec", 8.0)))

            # If there is a dramatic silence gap between last story frame and card, hold last story frame across it
            if fi == len(story_frames) - 1 and card_frames:
                card_ft = timing_by_idx.get(card_frames[0]["index"])
                if ft and card_ft and float(card_ft["start_sec"]) > float(ft["end_sec"]):
                    dur += float(card_ft["start_sec"]) - float(ft["end_sec"])

            clip_out = os.path.join(tmpd, f"clip_{idx:02d}.mp4")
            src_mp4 = os.path.join(node_media_dir, f"frame_{idx:02d}.mp4")
            src_png = os.path.join(node_media_dir, f"frame_{idx:02d}.png")

            if os.path.exists(src_mp4):
                _conform_video_clip(src_mp4, clip_out, dur, res, fps, pixel_crisp=pixel_crisp, clip_extend=clip_extend)
            elif os.path.exists(src_png):
                cam = (fr.get("storyboard") or {}).get("visual", {}).get("camera_move", "slow push-in")
                _animate_still_image(src_png, clip_out, dur, res, fps, camera_move=cam, pixel_crisp=pixel_crisp)
            elif preview_placeholders:
                ph_png = os.path.join(tmpd, f"ph_{idx:02d}.png")
                _render_placeholder_frame(fr, sdoc, res, ph_png, style_name=style_name, theme=theme)
                _animate_still_image(ph_png, clip_out, dur, res, fps, camera_move="slow push-in", pixel_crisp=True)
            else:
                raise FileNotFoundError(
                    f"Missing generated media for Frame {idx}: expected {src_mp4} or {src_png} "
                    f"(or pass --preview-placeholders to test layout with 0 CU)."
                )
            clip_paths.append(clip_out)
            last_story_clip = clip_out

        # Render Choice / Ending Card
        for fr in card_frames:
            idx = fr["index"]
            ft = timing_by_idx.get(idx)
            dur = max(2.0, float(ft["duration_sec"])) if ft else float(fr.get("duration_sec", 6.0))
            bg_png = os.path.join(tmpd, "card_bg.png")
            if last_story_clip:
                _extract_last_frame(last_story_clip, bg_png)
            else:
                Image.new("RGB", (int(res[0]), int(res[1])), (10, 14, 24)).save(bg_png)
            ov_png = os.path.join(tmpd, "card_overlay.png")
            _render_choice_or_ending_overlay(fr, sdoc, res, safe_zone, theme, ov_png)
            card_mp4 = os.path.join(tmpd, f"clip_{idx:02d}_card.mp4")
            _render_card_clip(bg_png, ov_png, card_mp4, dur, res, fps)
            clip_paths.append(card_mp4)

        # Concatenate all video clips cleanly
        vlist = os.path.join(tmpd, "video_concat.txt")
        with open(vlist, "w", encoding="utf-8") as f:
            for cp in clip_paths:
                f.write(f"file '{cp}'\n")
        base_mp4 = os.path.join(tmpd, "base_video.mp4")
        _run(
            [
                "ffmpeg", "-y", "-v", "error",
                "-f", "concat", "-safe", "0", "-i", vlist,
                "-c", "copy",
                base_mp4,
            ],
            desc="concat video clips",
        )

        # Final master mux: overlay Safe-Zone captions (only during story frames so they don't cover Choice Card!) + audio
        story_end_sec = (
            float(timing_by_idx[card_frames[0]["index"]]["start_sec"])
            if card_frames and card_frames[0]["index"] in timing_by_idx
            else total_dur
        )
        story_words = [w for w in timing.get("words", []) if float(w["start"]) < story_end_sec - 0.05]

        if burn_subtitles and story_words:
            subs_manifest = _build_subtitle_track_concat(story_words, total_dur, res, safe_zone, theme, tmpd)
            _run(
                [
                    "ffmpeg", "-y", "-v", "error",
                    "-i", base_mp4,
                    "-f", "concat", "-safe", "0", "-i", subs_manifest,
                    "-i", audio_path,
                    "-filter_complex", "[0:v][1:v]overlay=0:0:shortest=0,format=yuv420p[vout]",
                    "-map", "[vout]",
                    "-map", "2:a",
                    "-c:v", "libx264", "-profile:v", "high", "-preset", "medium", "-crf", "19",
                    "-r", str(fps),
                    "-c:a", "aac", "-b:a", "192k", "-ar", "48000", "-ac", "2",
                    "-movflags", "+faststart",
                    "-shortest",
                    out_mp4,
                ],
                desc="final master mux with subtitles",
            )
        else:
            _run(
                [
                    "ffmpeg", "-y", "-v", "error",
                    "-i", base_mp4,
                    "-i", audio_path,
                    "-map", "0:v", "-map", "1:a",
                    "-c:v", "libx264", "-profile:v", "high", "-preset", "medium", "-crf", "19",
                    "-r", str(fps),
                    "-c:a", "aac", "-b:a", "192k", "-ar", "48000", "-ac", "2",
                    "-movflags", "+faststart",
                    "-shortest",
                    out_mp4,
                ],
                desc="final master mux",
            )

    final_dur = round(probe_duration(out_mp4), 2)
    return out_mp4, final_dur


def main():
    ap = argparse.ArgumentParser(description="Assemble final 1080x1920 @ 30fps Shorts MP4 via FFmpeg + Pillow")
    ap.add_argument("--config")
    ap.add_argument("--story", help="Path to story YAML/JSON file (e.g. stories/akrum.yaml)")
    ap.add_argument("--out-name", help="Story folder name under out/ (e.g. akrum)")
    ap.add_argument("--version", help="Specific version folder (e.g. v3 or 3; default: latest)")
    ap.add_argument("--plan", help="Explicit path to plan.json")
    ap.add_argument("--style-file", help="Optional modular style preset YAML (overrides card theme / pixel scaling)")
    ap.add_argument("--node", nargs="+", required=True, help="Short id(s) to assemble, e.g. n001")
    ap.add_argument("--media-dir", help="Custom folder containing frame_01.mp4/.png")
    ap.add_argument("--dry-audio", action="store_true", help="Use clean voice-only track (_voice.mp3) instead of _mix.mp3")
    ap.add_argument("--preview-placeholders", action="store_true", help="Render 0-CU styled preview frames if media is missing")
    ap.add_argument("--no-subtitles", action="store_true", help="Do not burn captions onto video")
    ap.add_argument("--clip-extend", choices=["slow", "pingpong"], default="slow", help="How to extend short I2V clips: forward slow-motion (default) or pingpong")
    args = ap.parse_args()

    cfg = load_config(args.config)
    apply_style_file(cfg, style_file=args.style_file, story_file=args.story)
    _, out_dir = resolve_story_output(
        cfg,
        story_file=args.story,
        out_name=args.out_name,
        version=args.version,
        plan_override=args.plan,
    )
    cfg["paths"]["out_dir"] = out_dir
    vcfg = video_spec(cfg)

    sb_path = os.path.join(out_dir, "storyboard.json")
    if not os.path.exists(sb_path):
        sys.exit(f"storyboard.json not found in {out_dir}. Run src/storyboard.py first.")
    with open(sb_path, encoding="utf-8") as f:
        sb_doc = json.load(f)

    for nid in args.node:
        t0 = time.time()
        print(f"Assembling {nid} (1080x1920 @ {vcfg['fps']}fps)...", flush=True)
        out_mp4, dur = assemble_short_video(
            out_dir,
            nid,
            sb_doc,
            vcfg,
            media_dir=args.media_dir,
            dry_audio=args.dry_audio,
            preview_placeholders=args.preview_placeholders,
            burn_subtitles=not args.no_subtitles,
            clip_extend=args.clip_extend,
        )
        size_mb = os.path.getsize(out_mp4) / (1024 * 1024)
        print(f"  done in {time.time() - t0:.1f}s -> {out_mp4} ({dur}s, {size_mb:.2f} MB)", flush=True)


if __name__ == "__main__":
    main()
