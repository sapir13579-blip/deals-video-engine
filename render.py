#!/usr/bin/env python3
"""סוכן הדילים — video engine.

Turns one approved script into a vertical 9:16 MP4:
  real product photos (slow zoom over a blurred fill) + Hebrew voice (Gemini TTS)
  + captions timed to each spoken sentence (never before the voice) + ad/AI label.

Usage:
  python3 render.py job.json out.mp4            # one job from a file
  python3 render.py --queue                     # take jobs from the app, render, upload, report
Env: GEMINI_API_KEY, (queue mode) APP_URL, RENDER_KEY, GITHUB_TOKEN, GITHUB_REPOSITORY
"""
import base64, json, os, subprocess, sys, tempfile, time, urllib.request, urllib.error, wave, shutil

W, H, FPS = 1080, 1920, 30
HERE = os.path.dirname(os.path.abspath(__file__))
FFMPEG = shutil.which("ffmpeg") or os.path.expanduser("~/.local/bin/ffmpeg")
TTS_MODEL = os.environ.get("TTS_MODEL", "gemini-2.5-flash-preview-tts")
VOICE = os.environ.get("TTS_VOICE", "Kore")
GAP = 0.25  # seconds of silence between sentences


def http(url, data=None, headers=None, method=None, timeout=120):
    headers = {"user-agent": "deals-robot/1.0", **(headers or {})}
    req = urllib.request.Request(url, data=data, headers=headers, method=method)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return r.read()
    except urllib.error.HTTPError as e:
        e.body = e.read().decode("utf-8", "ignore")
        daily = " (daily limit: per day)" if "PerDay" in e.body or "per day" in e.body else ""
        raise RuntimeError(f"HTTP {e.code}{daily}: {e.body[:300]}") from e


def tts_mac(text, out_wav):
    """Preview voice on a Mac (built-in Hebrew voice Carmit). Not used in the cloud."""
    aiff = out_wav + ".aiff"
    spoken = " [[slnc 700]] ".join(x.strip() for x in text.split("\n\n") if x.strip())
    subprocess.run(["say", "-v", os.environ.get("MAC_VOICE", "Carmit"), "-r", "185", "-o", aiff, spoken], check=True)
    subprocess.run([FFMPEG, "-loglevel", "error", "-y", "-i", aiff, "-ac", "1", "-ar", "24000", out_wav], check=True)


def tts(text, out_wav, pause=False):
    if os.environ.get("TTS_ENGINE") == "mac":
        return tts_mac(text, out_wav)
    """Hebrew speech -> 24kHz mono wav. Retries on short rate limits; a daily limit fails at once."""
    lead = "קראי בעברית, בטון חם וטבעי ובקצב של סרטון קצר, בדיוק את הטקסט הבא ולא שום דבר אחר"
    if pause:
        lead += ", ועצרי שנייה שלמה של שקט בין כל משפט למשפט"
    body = {"contents": [{"parts": [{"text": lead + ":\n" + text}]}],
            "generationConfig": {"responseModalities": ["AUDIO"], "speechConfig": {"voiceConfig": {"prebuiltVoiceConfig": {"voiceName": VOICE}}}}}
    url = f"https://generativelanguage.googleapis.com/v1beta/models/{TTS_MODEL}:generateContent"
    for attempt in range(5):
        try:
            res = json.loads(http(url, json.dumps(body).encode(), {"x-goog-api-key": os.environ["GEMINI_API_KEY"], "content-type": "application/json"}))
            pcm = base64.b64decode(res["candidates"][0]["content"]["parts"][0]["inlineData"]["data"])
            with wave.open(out_wav, "wb") as w:
                w.setnchannels(1); w.setsampwidth(2); w.setframerate(24000); w.writeframes(pcm)
            return len(pcm) / 2 / 24000
        except Exception as e:  # 429 / 5xx: wait and retry
            if attempt == 4 or "per day" in str(e):
                raise
            time.sleep(8 * (attempt + 1))


def speech_spans(wav, n):
    """Split one voice track into n sentence spans (start, end) by its longest pauses."""
    r = subprocess.run([FFMPEG, "-hide_banner", "-i", wav, "-af", "silencedetect=noise=-38dB:d=0.25", "-f", "null", "-"], capture_output=True, text=True)
    import re
    st = [float(x) for x in re.findall(r"silence_start: ([\d.]+)", r.stderr)]
    en = [float(x) for x in re.findall(r"silence_end: ([\d.]+)", r.stderr)]
    with wave.open(wav) as w:
        dur = w.getnframes() / w.getframerate()
    sil = [(a, b) for a, b in zip(st, en)]
    lead = sil[0][1] if sil and sil[0][0] < 0.05 else 0.0
    tail = sil[-1][0] if sil and abs(sil[-1][1] - dur) < 0.05 else (st[-1] if len(st) > len(en) else dur)
    inner = [(a, b) for a, b in sil if a > lead + 0.1 and b < tail - 0.1]
    if len(inner) < n - 1:
        raise RuntimeError(f"found {len(inner)} pauses for {n} sentences; the voice ran sentences together")
    cut = sorted(sorted(inner, key=lambda x: x[1] - x[0], reverse=True)[: n - 1])
    spans, cur = [], lead
    for a, b in cut:
        spans.append((cur, a)); cur = b
    spans.append((cur, tail))
    return spans


def ass_time(t):
    h, r = divmod(t, 3600); m, s = divmod(r, 60)
    return f"{int(h)}:{int(m):02d}:{s:05.2f}"


def wrap(text, n=22):
    """Up to 2–3 short lines so captions stay big and readable."""
    words, lines, cur = text.split(), [], ""
    for w in words:
        if cur and len(cur) + 1 + len(w) > n:
            lines.append(cur); cur = w
        else:
            cur = (cur + " " + w).strip()
    if cur:
        lines.append(cur)
    return "\\N".join(lines)


def esc(t):
    return t.replace("{", "(").replace("}", ")").replace("\n", " ")


def build_ass(segs, total, job, path):
    label = job.get("label") or "פרסומת · קישורי שותפים · נוצר בבינה מלאכותית"
    price = job.get("price")
    head = f"""[Script Info]
ScriptType: v4.00+
PlayResX: {W}
PlayResY: {H}
WrapStyle: 2

[V4+ Styles]
Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding
Style: Cap,Rubik,70,&H00FFFFFF,&H00FFFFFF,&H50000000,&H50000000,-1,0,0,0,100,100,0,0,3,16,0,2,80,80,470,177
Style: Hook,Rubik,92,&H00FFFFFF,&H00FFFFFF,&H00301E6E,&H00301E6E,-1,0,0,0,100,100,0,0,3,26,0,8,60,60,250,177
Style: Label,Rubik,34,&H00FFFFFF,&H00FFFFFF,&H00000000,&H96000000,0,0,0,0,100,100,0,0,3,10,0,8,40,40,70,177
Style: Price,Rubik,70,&H006E1F30,&H006E1F30,&H00FFFFFF,&H00FFFFFF,-1,0,0,0,100,100,0,0,3,22,0,2,60,60,330,177

[Events]
Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text
"""
    ev = [f"Dialogue: 2,{ass_time(0)},{ass_time(total)},Label,,0,0,0,,{esc(label)}"]
    for i, (start, end, text, kind) in enumerate(segs):
        style = "Hook" if kind == "hook" else "Cap"
        ev.append(f"Dialogue: 1,{ass_time(start)},{ass_time(end)},{style},,0,0,0,,{{\\fad(80,80)}}{esc(wrap(text, 16 if kind == 'hook' else 22))}")
    if price:
        # price shows from the second sentence until the call to action
        p_start = segs[1][0] if len(segs) > 1 else 0
        p_end = segs[-1][0] if len(segs) > 2 else total
        ev.append(f"Dialogue: 1,{ass_time(p_start)},{ass_time(p_end)},Price,,0,0,0,,{{\\fad(120,120)}}בערך ₪{esc(str(price))}")
    with open(path, "w", encoding="utf-8") as f:
        f.write(head + "\n".join(ev) + "\n")


def fetch_images(urls, tmp):
    paths = []
    for i, u in enumerate(urls[:4]):
        if not u:
            continue
        p = os.path.join(tmp, f"img{i}")
        if u.startswith("http"):
            try:
                open(p, "wb").write(http(u, headers={"user-agent": "Mozilla/5.0"}))
            except Exception as e:
                print("image failed", u, e); continue
        else:
            shutil.copy(u, p)
        paths.append(p)
    if not paths:
        raise SystemExit("no product image — a video is never made without the real product photo")
    return paths


def render(job, out):
    tmp = tempfile.mkdtemp()
    # 1) voice: ONE speech call for the whole script (free tier = 10 calls a day),
    #    then find each sentence by the pauses between them. A caption starts only
    #    when its sentence actually starts, never before.
    parts = [(job["hook"], "hook")] + [(l, "line") for l in job.get("lines", []) if l.strip()] + [(job["cta"], "cta")]
    raw = os.path.join(tmp, "raw.wav")
    from align import align
    for attempt in range(2):  # the voice sometimes drops words: listen, and if so record once more
        tts("\n\n".join(t for t, _ in parts), raw, pause=True)
        try:
            spans, heard = align(raw, [t for t, _ in parts])
            break
        except ValueError:
            if attempt == 1:
                raise
    voice = os.path.join(tmp, "voice.wav")
    shutil.copy(raw, voice)
    # +0.08s: a caption may come a hair late, never before the word
    segs = [(a + 0.08, b, text, kind) for (a, b), (text, kind) in zip(spans, parts)]
    total = spans[-1][1] + 0.5
    # 3) pictures: each photo gets an equal share, slow zoom, blurred fill behind
    imgs = fetch_images(job.get("images", []), tmp)
    per = total / len(imgs)
    clips = []
    for i, p in enumerate(imgs):
        c = os.path.join(tmp, f"c{i}.mp4")
        frames = int(per * FPS) + 1
        z = "1+0.0009*on" if i % 2 == 0 else "1.12-0.0009*on"
        vf = (f"[0:v]scale={W}:{H}:force_original_aspect_ratio=increase,crop={W}:{H},boxblur=30:2,eq=brightness=-0.08[bg];"
              f"[0:v]scale=960:1100:force_original_aspect_ratio=decrease,pad=ceil(iw/2)*2:ceil(ih/2)*2,"
              f"zoompan=z='{z}':x='iw/2-(iw/zoom/2)':y='ih/2-(ih/zoom/2)':d={frames}:s=960x1100:fps={FPS}[fg];"
              f"[bg][fg]overlay=(W-w)/2:(H-h)/2-60,format=yuv420p")
        subprocess.run([FFMPEG, "-loglevel", "error", "-y", "-loop", "1", "-i", p, "-filter_complex", vf, "-t", f"{per:.3f}", "-r", str(FPS), "-c:v", "libx264", "-preset", "veryfast", "-crf", "20", c], check=True)
        clips.append(c)
    vl = os.path.join(tmp, "v.txt")
    with open(vl, "w") as f:
        f.writelines(f"file '{c}'\n" for c in clips)
    ass = os.path.join(tmp, "t.ass")
    build_ass(segs, total, job, ass)
    fonts = os.path.join(HERE, "fonts")
    music = job.get("music")
    inputs = [FFMPEG, "-loglevel", "error", "-y", "-f", "concat", "-safe", "0", "-i", vl, "-i", voice]
    af = "[1:a]loudnorm=I=-14:TP=-1.5,aresample=44100[a]"
    if music and os.path.exists(music):
        inputs += ["-stream_loop", "-1", "-i", music]
        af = "[1:a]loudnorm=I=-14:TP=-1.5,aresample=44100[v];[2:a]volume=0.08,aresample=44100[m];[v][m]amix=inputs=2:duration=first:dropout_transition=0[a]"
    cmd = inputs + ["-filter_complex", f"[0:v]subtitles={ass}:fontsdir={fonts}[vo];{af}", "-map", "[vo]", "-map", "[a]",
                    "-t", f"{total:.2f}", "-c:v", "libx264", "-preset", "medium", "-crf", "21", "-pix_fmt", "yuv420p", "-r", str(FPS),
                    "-c:a", "aac", "-b:a", "160k", "-movflags", "+faststart", out]
    subprocess.run(cmd, check=True)
    shutil.rmtree(tmp, ignore_errors=True)
    return {"seconds": round(total, 1), "captions": [{"start": round(s, 2), "end": round(e, 2), "text": x} for s, e, x, _ in segs]}


# ---------- queue mode (GitHub Actions) ----------
def app(path, body=None):
    data = json.dumps(body).encode() if body is not None else None
    return json.loads(http(os.environ["APP_URL"].rstrip("/") + "/api/robot/" + path, data,
                           {"x-render-key": os.environ["RENDER_KEY"], "content-type": "application/json"}, "POST" if data else "GET"))


def upload_release(path, name):
    repo, tok = os.environ["GITHUB_REPOSITORY"], os.environ["GITHUB_TOKEN"]
    hdr = {"authorization": f"Bearer {tok}", "accept": "application/vnd.github+json"}
    tag = "videos"
    try:
        rel = json.loads(http(f"https://api.github.com/repos/{repo}/releases/tags/{tag}", headers=hdr))
    except Exception:
        rel = json.loads(http(f"https://api.github.com/repos/{repo}/releases", json.dumps({"tag_name": tag, "name": "videos", "body": "סרטונים שנוצרו אוטומטית"}).encode(), {**hdr, "content-type": "application/json"}, "POST"))
    up = rel["upload_url"].split("{")[0] + "?name=" + name
    res = json.loads(http(up, open(path, "rb").read(), {**hdr, "content-type": "video/mp4"}, "POST", timeout=300))
    return res["browser_download_url"]


def queue():
    done = 0
    while done < int(os.environ.get("MAX_JOBS", "5")):
        j = app("next")
        job = j.get("job")
        if not job:
            print("no jobs"); break
        out = f"/tmp/{job['id']}.mp4"
        try:
            info = render(job, out)
            url = upload_release(out, f"{job['id']}-{int(time.time())}.mp4")
            app("done", {"id": job["id"], "url": url, **info})
            print("rendered", job["id"], url)
        except SystemExit as e:
            app("done", {"id": job["id"], "error": str(e)})
        except Exception as e:
            if "per day" in str(e):  # free voice quota is used up for today: give the job back, stop
                app("done", {"id": job["id"], "retry": True}); print("voice quota used up for today"); break
            app("done", {"id": job["id"], "error": f"{type(e).__name__}: {e}"[:300]})
        done += 1


if __name__ == "__main__":
    if sys.argv[1:2] == ["--queue"]:
        queue()
    else:
        print(json.dumps(render(json.load(open(sys.argv[1], encoding="utf-8")), sys.argv[2]), ensure_ascii=False))
