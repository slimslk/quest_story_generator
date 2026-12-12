import argparse
import asyncio
import json
import os
import re
import subprocess
import sys
import tempfile
import time

import edge_tts

from llm import load_config
from story_paths import resolve_story_output
from storyboard import save_storyboard
from write_story import story_path, video_spec


DEFAULT_NARRATOR_VOICE = "en-US-ChristopherNeural"
DEFAULT_RATE = "-6%"
DEFAULT_PITCH = "-2Hz"


def _run(cmd, desc="command"):
    proc = subprocess.run(cmd, capture_output=True, text=True)
    if proc.returncode != 0:
        raise RuntimeError(f"{desc} failed (rc={proc.returncode}):\n{proc.stderr.strip()}")
    return proc


def probe_duration(path):
    proc = _run(
        [
            "ffprobe",
            "-v", "error",
            "-show_entries", "format=duration",
            "-of", "default=noprint_wrappers=1:nokey=1",
            path,
        ],
        desc=f"ffprobe {path}",
    )
    return float(proc.stdout.strip())


def measure_lufs(path):
    proc = subprocess.run(
        [
            "ffmpeg",
            "-i", path,
            "-af", "loudnorm=I=-14:TP=-1.0:LRA=9:print_format=json",
            "-f", "null", "-",
        ],
        capture_output=True,
        text=True,
    )
    m = re.search(r"\{[^{}]*\"input_i\"[^{}]*\}", proc.stderr, re.S)
    if not m:
        return None
    try:
        return json.loads(m.group(0))
    except Exception:
        return None


async def _synth_segment_async(text, voice, out_mp3, rate, pitch):
    # Microsoft MultilingualNeural voices reject non-zero pitch shifts (close code 1006)
    eff_pitch = "+0Hz" if "Multilingual" in (voice or "") else pitch
    attempts = [(rate, eff_pitch)]
    if eff_pitch != "+0Hz":
        attempts.append((rate, "+0Hz"))

    last_err = None
    for r, p in attempts:
        try:
            comm = edge_tts.Communicate(
                text,
                voice=voice,
                rate=r,
                pitch=p,
                boundary="WordBoundary",
            )
            words = []
            with open(out_mp3, "wb") as f:
                async for chunk in comm.stream():
                    ctype = chunk.get("type")
                    if ctype == "audio":
                        f.write(chunk["data"])
                    elif ctype == "WordBoundary":
                        start_s = chunk["offset"] / 10_000_000.0
                        dur_s = chunk["duration"] / 10_000_000.0
                        words.append({
                            "word": chunk["text"],
                            "start": round(start_s, 3),
                            "end": round(start_s + dur_s, 3),
                        })
            return words
        except Exception as e:
            last_err = e
    raise last_err


def _fallback_word_timings(text, dur_sec):
    toks = text.split()
    if not toks or dur_sec <= 0:
        return []
    step = dur_sec / len(toks)
    return [
        {"word": w, "start": round(i * step, 3), "end": round((i + 1) * step, 3)}
        for i, w in enumerate(toks)
    ]


def _make_silence_wav(dur_sec, out_wav):
    _run(
        [
            "ffmpeg", "-y", "-v", "error",
            "-f", "lavfi",
            "-i", f"anullsrc=r=48000:cl=stereo:d={max(0.05, dur_sec):.3f}",
            "-c:a", "pcm_s16le",
            out_wav,
        ],
        desc="generate silence",
    )


def _decode_to_wav(in_path, out_wav):
    _run(
        [
            "ffmpeg", "-y", "-v", "error",
            "-i", in_path,
            "-ar", "48000", "-ac", "2",
            "-c:a", "pcm_s16le",
            out_wav,
        ],
        desc=f"decode {in_path}",
    )


def _fmt_srt_ts(sec):
    ms = max(0, int(round(sec * 1000)))
    h = ms // 3_600_000
    m = (ms % 3_600_000) // 60_000
    s = (ms % 60_000) // 1000
    rem = ms % 1000
    return f"{h:02d}:{m:02d}:{s:02d},{rem:03d}"


def _fmt_ass_ts(sec):
    cs = max(0, int(round(sec * 100)))
    h = cs // 360_000
    m = (cs % 360_000) // 6000
    s = (cs % 6000) // 100
    rem = cs % 100
    return f"{h}:{m:02d}:{s:02d}.{rem:02d}"


def _group_subtitle_chunks(word_events, max_words=4, max_chars=26, gap_break=0.55):
    """Group word timings into punchy 3-4 word Shorts caption blocks."""
    chunks = []
    cur = []
    cur_chars = 0
    for ev in word_events:
        w = ev["word"]
        if cur:
            gap = ev["start"] - cur[-1]["end"]
            prev_end_punct = bool(re.search(r"[.!?:;]$", cur[-1]["word"]))
            if (
                len(cur) >= max_words
                or cur_chars + len(w) + 1 > max_chars
                or gap >= gap_break
                or prev_end_punct
            ):
                chunks.append(cur)
                cur = []
                cur_chars = 0
        cur.append(ev)
        cur_chars += len(w) + (1 if len(cur) > 1 else 0)
    if cur:
        chunks.append(cur)
    return chunks


def write_srt(word_events, path):
    chunks = _group_subtitle_chunks(word_events)
    lines = []
    for idx, grp in enumerate(chunks, 1):
        start = grp[0]["start"]
        end = max(start + 0.25, grp[-1]["end"])
        text = " ".join(w["word"] for w in grp)
        lines.append(f"{idx}\n{_fmt_srt_ts(start)} --> {_fmt_srt_ts(end)}\n{text}\n")
    with open(path, "w", encoding="utf-8") as f:
        f.write("\n".join(lines))


def write_ass(word_events, path, vcfg):
    """Generate Shorts-styled ASS subtitles positioned strictly inside universal safe_zone_px."""
    res = vcfg.get("resolution", [1080, 1920])
    w_px, h_px = int(res[0]), int(res[1])
    sz = vcfg.get("safe_zone_px", {"top": 250, "bottom": 420, "left": 80, "right": 150})
    margin_v = int(sz.get("bottom", 420)) + 60
    margin_l = max(80, int(sz.get("left", 80)))
    margin_r = max(150, int(sz.get("right", 150)))

    header = (
        "[Script Info]\n"
        "ScriptType: v4.00+\n"
        f"PlayResX: {w_px}\n"
        f"PlayResY: {h_px}\n"
        "ScaledBorderAndShadow: yes\n\n"
        "[V4+ Styles]\n"
        "Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, "
        "Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, "
        "Alignment, MarginL, MarginR, MarginV, Encoding\n"
        f"Style: ShortsCap,Arial,62,&H00FFFFFF,&H0000D7FF,&H00000000,&H80000000,"
        f"-1,0,0,0,100,100,0,0,1,5,2,2,{margin_l},{margin_r},{margin_v},1\n\n"
        "[Events]\n"
        "Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text\n"
    )

    chunks = _group_subtitle_chunks(word_events)
    events = []
    for grp in chunks:
        c_start = grp[0]["start"]
        c_end = max(c_start + 0.25, grp[-1]["end"])
        # Emit karaoke-highlighted word sequence inside each short block
        parts = []
        cursor = c_start
        for ev in grp:
            pad_cs = max(0, int(round((ev["start"] - cursor) * 100)))
            dur_cs = max(8, int(round((ev["end"] - ev["start"]) * 100)))
            safe_w = ev["word"].replace("{", "(").replace("}", ")")
            if pad_cs > 0:
                parts.append(f"{{\\k{pad_cs}}}")
            parts.append(f"{{\\kf{dur_cs}}}{safe_w}")
            cursor = max(cursor, ev["end"])
        line = " ".join(parts).replace("} ", "} ")
        events.append(f"Dialogue: 0,{_fmt_ass_ts(c_start)},{_fmt_ass_ts(c_end)},ShortsCap,,0,0,0,,{line}")

    with open(path, "w", encoding="utf-8") as f:
        f.write(header + "\n".join(events) + "\n")


def _generate_procedural_ambience(dur_sec, out_wav):
    """Synthesize a dark, subtle cinematic room drone + soft filtered air bed purely via FFmpeg."""
    d = max(5.0, dur_sec + 1.0)
    # Layer 1: deep warm low drone (55 Hz + 82.4 Hz subtle slow beat)
    # Layer 2: soft dark air draft (brown noise lowpassed at 360 Hz)
    fade_out_start = max(0.5, d - 2.0)
    flt = (
        f"[0:a]lowpass=f=180,volume=0.055[drone];"
        f"[1:a]highpass=f=45,lowpass=f=360,volume=0.065[air];"
        f"[drone][air]amix=inputs=2:normalize=0,"
        f"afade=t=in:st=0:d=1.2,afade=t=out:st={fade_out_start:.2f}:d=1.8[bed]"
    )
    _run(
        [
            "ffmpeg", "-y", "-v", "error",
            "-f", "lavfi",
            "-i", f"aevalsrc=0.45*sin(2*PI*55*t)+0.30*sin(2*PI*82.41*t)+0.25*sin(2*PI*110.3*t):s=48000:c=stereo:d={d:.3f}",
            "-f", "lavfi",
            "-i", f"anoisesrc=color=brown:r=48000:a=0.35:d={d:.3f}",
            "-filter_complex", flt,
            "-map", "[bed]",
            "-c:a", "pcm_s16le",
            out_wav,
        ],
        desc="generate procedural dark ambience",
    )


def _mix_with_ambience(voice_wav, amb_path, out_mp3, total_dur, target_lufs=-14.0):
    """Mix voiceover with ambient bed using sidechain ducking + broadcast loudnorm (-14 LUFS)."""
    flt = (
        f"[0:a]highpass=f=65,acompressor=threshold=-20dB:ratio=2.5:attack=10:release=120,asplit=2[vo_main][vo_sc];"
        f"[1:a]aloop=loop=-1:size=2e+09,atrim=0:{total_dur:.3f},aresample=48000,"
        f"aformat=channel_layouts=stereo,volume=0.75[bed_raw];"
        f"[bed_raw][vo_sc]sidechaincompress=threshold=0.025:ratio=4.5:attack=35:release=320:makeup=1[bed_ducked];"
        f"[vo_main][bed_ducked]amix=inputs=2:duration=first:dropout_transition=1.5:normalize=0,"
        f"loudnorm=I={target_lufs}:TP=-1.0:LRA=9[mix]"
    )
    _run(
        [
            "ffmpeg", "-y", "-v", "error",
            "-i", voice_wav,
            "-i", amb_path,
            "-filter_complex", flt,
            "-map", "[mix]",
            "-ar", "48000", "-ac", "2",
            "-c:a", "libmp3lame", "-b:a", "192k",
            out_mp3,
        ],
        desc="mix voiceover + ambience",
    )


def _export_dry_voice(voice_wav, out_mp3, target_lufs=-14.0):
    _run(
        [
            "ffmpeg", "-y", "-v", "error",
            "-i", voice_wav,
            "-af", f"highpass=f=65,loudnorm=I={target_lufs}:TP=-1.0:LRA=9",
            "-ar", "48000", "-ac", "2",
            "-c:a", "libmp3lame", "-b:a", "192k",
            out_mp3,
        ],
        desc="export dry normalized voiceover",
    )


def _voice_for_speaker(speaker, cast_voices, narrator_voice):
    if speaker == "narrator" or not speaker:
        return narrator_voice
    info = (cast_voices or {}).get(speaker) or {}
    return info.get("suggested_edge_voice") or narrator_voice


async def render_short_audio(short_doc, cast_voices, vcfg, out_audio_dir,
                             narrator_voice=DEFAULT_NARRATOR_VOICE,
                             rate=DEFAULT_RATE, pitch=DEFAULT_PITCH,
                             ambience_mode="procedural", narrate_card=True):
    nid = short_doc["id"]
    os.makedirs(out_audio_dir, exist_ok=True)
    target_lufs = float(vcfg.get("audio_lufs", -14.0))

    word_events = []
    frame_timings = []
    concat_wavs = []
    cursor = 0.0

    with tempfile.TemporaryDirectory() as tmpd:
        seg_counter = 0

        def add_silence(sec):
            nonlocal cursor, seg_counter
            if sec <= 0.02:
                return
            seg_counter += 1
            swav = os.path.join(tmpd, f"sil_{seg_counter:04d}.wav")
            _make_silence_wav(sec, swav)
            dur = probe_duration(swav)
            concat_wavs.append(swav)
            cursor = round(cursor + dur, 3)

        # Tiny 0.25s lead-in so first word never clips on TikTok/Reels autoplay
        add_silence(0.25)

        for fr in short_doc.get("frames", []):
            kind = fr.get("kind", "story")
            f_start = cursor
            sb = fr.get("storyboard") or {}
            vo = sb.get("voiceover") or {}
            segs = vo.get("segments") or []

            if kind != "story":
                # Dramatic beat before choice/ending card
                add_silence(0.55)
                f_start = cursor
                if not narrate_card:
                    hold = float(vcfg.get("choice_card_sec", 6) if kind == "choice" else vcfg.get("ending_card_sec", 5))
                    add_silence(hold)
                    frame_timings.append({
                        "index": fr["index"],
                        "kind": kind,
                        "beat_role": fr.get("beat_role", kind),
                        "start_sec": round(f_start, 3),
                        "end_sec": round(cursor, 3),
                        "duration_sec": round(cursor - f_start, 3),
                    })
                    continue

            if not segs and fr.get("text"):
                segs = [{"speaker": "narrator", "text": fr["text"], "pause_after_ms": 350}]

            for s_idx, seg in enumerate(segs):
                stext = (seg.get("text") or "").strip()
                if not stext:
                    continue
                seg_counter += 1
                spk = seg.get("speaker", "narrator")
                voice = _voice_for_speaker(spk, cast_voices, narrator_voice)
                seg_rate = rate if spk == "narrator" else "+0%"
                seg_pitch = pitch if spk == "narrator" else "+0Hz"

                mp3_p = os.path.join(tmpd, f"seg_{seg_counter:04d}.mp3")
                wav_p = os.path.join(tmpd, f"seg_{seg_counter:04d}.wav")
                w_ev = await _synth_segment_async(stext, voice, mp3_p, seg_rate, seg_pitch)
                _decode_to_wav(mp3_p, wav_p)
                dur = probe_duration(wav_p)
                if not w_ev:
                    w_ev = _fallback_word_timings(stext, dur)

                for ev in w_ev:
                    word_events.append({
                        "frame": fr["index"],
                        "speaker": spk,
                        "word": ev["word"],
                        "start": round(cursor + ev["start"], 3),
                        "end": round(cursor + min(dur, ev["end"]), 3),
                    })
                concat_wavs.append(wav_p)
                cursor = round(cursor + dur, 3)

                pause_ms = int(seg.get("pause_after_ms", 300))
                if s_idx < len(segs) - 1:
                    add_silence(pause_ms / 1000.0)
                elif kind == "story":
                    add_silence(max(0.30, pause_ms / 1000.0))

            # Ensure final choice/ending card has enough visual reading hold
            if kind != "story":
                min_hold = float(vcfg.get("choice_card_sec", 6) if kind == "choice" else vcfg.get("ending_card_sec", 5))
                elapsed = cursor - f_start
                add_silence(max(0.8, min_hold - elapsed))

            frame_timings.append({
                "index": fr["index"],
                "kind": kind,
                "beat_role": fr.get("beat_role", kind),
                "start_sec": round(f_start, 3),
                "end_sec": round(cursor, 3),
                "duration_sec": round(cursor - f_start, 3),
            })

        # Concatenate all WAV clips cleanly
        list_txt = os.path.join(tmpd, "concat.txt")
        with open(list_txt, "w", encoding="utf-8") as f:
            for w in concat_wavs:
                f.write(f"file '{w}'\n")
        voice_wav = os.path.join(tmpd, "voice_full.wav")
        _run(
            [
                "ffmpeg", "-y", "-v", "error",
                "-f", "concat", "-safe", "0", "-i", list_txt,
                "-c:a", "pcm_s16le",
                voice_wav,
            ],
            desc="concat voiceover wav",
        )
        total_dur = round(probe_duration(voice_wav), 3)

        voice_mp3 = os.path.join(out_audio_dir, f"{nid}_voice.mp3")
        _export_dry_voice(voice_wav, voice_mp3, target_lufs=target_lufs)

        mix_mp3 = None
        if ambience_mode and ambience_mode.lower() != "none":
            mix_mp3 = os.path.join(out_audio_dir, f"{nid}_mix.mp3")
            if ambience_mode.lower() == "procedural":
                amb_wav = os.path.join(tmpd, "ambience.wav")
                _generate_procedural_ambience(total_dur, amb_wav)
                amb_src = amb_wav
            else:
                if not os.path.exists(ambience_mode):
                    raise FileNotFoundError(f"Ambience file not found: {ambience_mode}")
                amb_src = ambience_mode
            _mix_with_ambience(voice_wav, amb_src, mix_mp3, total_dur, target_lufs=target_lufs)

    srt_path = os.path.join(out_audio_dir, f"{nid}.srt")
    ass_path = os.path.join(out_audio_dir, f"{nid}.ass")
    timing_path = os.path.join(out_audio_dir, f"{nid}.timing.json")
    write_srt(word_events, srt_path)
    write_ass(word_events, ass_path, vcfg)

    min_d = float(vcfg.get("min_duration_sec", 62))
    max_d = float(vcfg.get("max_duration_sec", 88))
    timing_doc = {
        "id": nid,
        "narrator_voice": narrator_voice,
        "rate": rate,
        "pitch": pitch,
        "ambience_mode": ambience_mode,
        "actual_duration_sec": total_dur,
        "monetization_ok": min_d <= total_dur <= max_d,
        "monetization_window_sec": [min_d, max_d],
        "files": {
            "voice_mp3": os.path.basename(voice_mp3),
            "mix_mp3": os.path.basename(mix_mp3) if mix_mp3 else None,
            "srt": os.path.basename(srt_path),
            "ass": os.path.basename(ass_path),
        },
        "frames": frame_timings,
        "words_count": len(word_events),
        "words": word_events,
    }
    with open(timing_path, "w", encoding="utf-8") as f:
        json.dump(timing_doc, f, ensure_ascii=False, indent=2)

    return timing_doc, voice_mp3, mix_mp3, srt_path, ass_path, timing_path


def main():
    ap = argparse.ArgumentParser(description="Synthesize Short voiceover, subtitles (.srt/.ass), and mixed audio")
    ap.add_argument("--config")
    ap.add_argument("--story", help="Path to story YAML/JSON file (e.g. stories/akrum.yaml)")
    ap.add_argument("--out-name", help="Story folder name under out/ (e.g. akrum)")
    ap.add_argument("--version", help="Specific version folder (e.g. v3 or 3; default: latest)")
    ap.add_argument("--plan", help="Explicit path to plan.json (uses story.json/storyboard.json alongside it)")
    ap.add_argument("--node", nargs="+", help="Render specific Short id(s), e.g. n001")
    ap.add_argument("--limit", type=int, default=0, help="Render at most N Shorts")
    ap.add_argument("--voice", default=DEFAULT_NARRATOR_VOICE, help=f"Edge-TTS narrator voice (default: {DEFAULT_NARRATOR_VOICE})")
    ap.add_argument("--rate", default=DEFAULT_RATE, help=f"Narrator speech rate (default: {DEFAULT_RATE.replace('%', '%%')})")
    ap.add_argument("--pitch", default=DEFAULT_PITCH, help=f"Narrator pitch shift (default: {DEFAULT_PITCH})")
    ap.add_argument("--ambience", default="procedural", help="Ambience track: 'procedural', path to audio file, or 'none'")
    ap.add_argument("--no-card-vo", action="store_true", help="Do not speak the final choice/ending card text")
    args = ap.parse_args()

    cfg = load_config(args.config)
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
        sp = story_path(cfg)
        if not os.path.exists(sp):
            sys.exit(f"Neither storyboard.json nor story.json found in {out_dir}")
        with open(sp, encoding="utf-8") as f:
            story = json.load(f)
        sb_path, sb_doc = save_storyboard(cfg, story, vcfg)
        print(f"Auto-built storyboard: {sb_path}", flush=True)
    else:
        with open(sb_path, encoding="utf-8") as f:
            sb_doc = json.load(f)

    shorts = sb_doc.get("shorts") or {}
    cast_voices = sb_doc.get("cast_voices") or {}
    if args.node:
        unknown = [nid for nid in args.node if nid not in shorts]
        if unknown:
            sys.exit(f"Unknown Short id(s): {', '.join(unknown)}")
        todo = [shorts[nid] for nid in args.node]
    else:
        todo = list(shorts.values())
    if args.limit and args.limit > 0:
        todo = todo[:args.limit]

    out_audio_dir = os.path.join(out_dir, "audio")
    for idx, sdoc in enumerate(todo, 1):
        t0 = time.time()
        print(f"[{idx}/{len(todo)}] voicing {sdoc['id']} ({args.voice}, rate={args.rate}, ambience={args.ambience})...", flush=True)
        tdoc, v_mp3, m_mp3, srt_p, ass_p, t_p = asyncio.run(
            render_short_audio(
                sdoc,
                cast_voices,
                vcfg,
                out_audio_dir,
                narrator_voice=args.voice,
                rate=args.rate,
                pitch=args.pitch,
                ambience_mode=args.ambience,
                narrate_card=not args.no_card_vo,
            )
        )
        lufs_info = measure_lufs(m_mp3 or v_mp3) or {}
        lufs_str = f", loudness={lufs_info.get('input_i', '?')} LUFS" if lufs_info else ""
        badge = "OK" if tdoc["monetization_ok"] else "SHORT/LONG"
        print(
            f"  done in {time.time() - t0:.1f}s | duration={tdoc['actual_duration_sec']:.1f}s [{badge}] "
            f"| words={tdoc['words_count']}{lufs_str}",
            flush=True,
        )
        print(f"  mix:   {m_mp3 or v_mp3}", flush=True)
        print(f"  voice: {v_mp3}", flush=True)
        print(f"  subs:  {srt_p}, {ass_p}", flush=True)


if __name__ == "__main__":
    main()
