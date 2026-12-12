"""Listen to the generated voice and place every caption exactly where its sentence starts.

The voice model sometimes skips or merges words, so the script is never trusted blindly:
the audio is transcribed with word timings, matched letter by letter against the script,
and the render fails if any sentence is (mostly) missing. A caption may start late, never early.
"""
import difflib, json, os, re, shutil, subprocess, tempfile

MODEL = os.environ.get("ASR_MODEL", "ivrit-ai/whisper-large-v3-turbo-ct2")
FINALS = str.maketrans("ךםןףץ", "כמנפצ")


def letters(t):
    return re.sub(r"[^א-ת0-9]", "", t.translate(FINALS))


NUM = set("""אחת אחד שתיים שניים שתי שני שלוש שלושה ארבע ארבעה חמש חמישה שש שישה שבע שבעה שמונה תשע תשעה עשר עשרה
עשרים שלושים ארבעים חמישים שישים שבעים שמונים תשעים מאה מאתיים מאות אלף אלפים נקודה""".split())


def is_num(w):
    w = re.sub(r"[^\u05d0-\u05ea]", "", w)
    return w in NUM or (len(w) > 2 and w[0] in "ומש" and w[1:] in NUM)


def words(wav, prompt):
    """[(word, start, end)] from faster-whisper (cloud) or mlx_whisper (Mac)."""
    try:
        from faster_whisper import WhisperModel
        import numpy as np, wave
        ff = shutil.which("ffmpeg") or os.path.expanduser("~/.local/bin/ffmpeg")
        w16 = wav + ".16k.wav"  # hand the model raw samples (avoids PyAV version clashes)
        subprocess.run([ff, "-loglevel", "error", "-y", "-i", wav, "-ac", "1", "-ar", "16000", "-c:a", "pcm_s16le", w16], check=True)
        with wave.open(w16) as f:
            audio = np.frombuffer(f.readframes(f.getnframes()), np.int16).astype(np.float32) / 32768.0
        m = WhisperModel(MODEL, device="cpu", compute_type="int8")
        segs, _ = m.transcribe(audio, language="he", word_timestamps=True, beam_size=5, vad_filter=False)
        return [(w.word, w.start, w.end) for s in segs for w in s.words]
    except ImportError:
        exe = shutil.which("mlx_whisper") or os.path.expanduser("~/.local/bin/mlx_whisper")
        out = tempfile.mkdtemp()
        subprocess.run([exe, wav, "--model", "mlx-community/whisper-large-v3-turbo", "--language", "he", "--word-timestamps", "True",
                        "--output-format", "json", "--output-dir", out], check=True, capture_output=True)
        r = json.load(open(os.path.join(out, os.path.splitext(os.path.basename(wav))[0] + ".json")))
        return [(w["word"], w["start"], w["end"]) for s in r["segments"] for w in s.get("words", [])]


def align(wav, sentences, min_cover=0.7):
    """-> [(start, end)] per sentence, or raise ValueError naming the sentence the voice dropped."""
    ws = words(wav, " ".join(sentences))
    heard, at = "", []
    for w, a, b in ws:
        L = letters(w)
        for i, ch in enumerate(L):  # spread a word's time over its letters; the first letter = word start
            heard += ch
            at.append(a if i == 0 else a + (b - a) * i / max(1, len(L)))
    want, owner, num = "", [], []
    for k, s in enumerate(sentences):
        for w in s.split():
            L = letters(w)
            want += L; owner += [k] * len(L); num += [is_num(w)] * len(L)
    sm = difflib.SequenceMatcher(None, want, heard, autojunk=False)
    first, got = [None] * len(sentences), [0] * len(sentences)
    # numbers are spoken as words but often transcribed as digits, so they don't count toward "was it said"
    need = [0] * len(sentences)
    for k, n_ in zip(owner, num):
        if not n_: need[k] += 1
    for blk in sm.get_matching_blocks():
        if blk.size < 3:  # stray single letters prove nothing
            continue
        for j in range(blk.size):
            k = owner[blk.a + j]
            if not num[blk.a + j]: got[k] += 1
            if first[k] is None:
                first[k] = at[blk.b + j]
    for k, s in enumerate(sentences):
        if need[k] >= 4 and got[k] / need[k] < min_cover or first[k] is None:
            raise ValueError(f"הקול דילג על המשפט: {s}")
    # the caption starts at the start of the word holding the first matched letter
    starts = []
    for k, t in enumerate(first):
        ws_start = max([a for _, a, _ in ws if a <= t + 1e-6] or [t])
        starts.append(max(ws_start, starts[-1] + 0.3 if starts else 0))
    end_all = ws[-1][2] if ws else starts[-1] + 2
    return [(starts[k], (starts[k + 1] - 0.05) if k + 1 < len(starts) else end_all + 0.3) for k in range(len(starts))], ws
