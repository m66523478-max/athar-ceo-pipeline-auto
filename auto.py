#!/usr/bin/env python3
"""أتمتة كاملة: فكرة -> بحث -> سيناريو -> مراجعة -> صوت -> مشاهد -> مونتاج -> صورة مصغرة -> (رفع اختياري).
يعمل على GitHub Actions (ملف auto.yml). المتغيرات: GEMINI_API_KEY و PEXELS_API_KEY (مطلوبان)،
و YT_CLIENT_ID / YT_CLIENT_SECRET / YT_REFRESH_TOKEN (اختياري للرفع)."""
import argparse, asyncio, json, os, pathlib, random, re, subprocess, sys, time
import urllib.error, urllib.parse, urllib.request

HERE = pathlib.Path(__file__).resolve().parent
KEY = os.environ.get("GEMINI_API_KEY", "")
PEXELS = os.environ.get("PEXELS_API_KEY", "")
MODEL = os.environ.get("GEMINI_MODEL", "gemini-3.5-flash-lite").replace("models/", "")
VOICE = os.environ.get("TTS_VOICE", "ar-SA-HamedNeural")
PRIVACY = os.environ.get("YT_PRIVACY", "private")

def log(*a): print(*a, flush=True)

def find(name):
    for p in (HERE / name, HERE / "system" / name, HERE.parent / "system" / name):
        if p.exists(): return p
    sys.exit(f"الملف {name} غير موجود بجانب auto.py")

def load():
    global AGENTS, CHANNEL, WF
    AGENTS = {a["id"]: a for a in json.loads(find("agents.json").read_text("utf-8"))}
    CHANNEL = json.loads(find("channel.json").read_text("utf-8"))
    WF = json.loads(find("workflows.json").read_text("utf-8"))

def system_prompt(a):
    c = CHANNEL
    rules = "\n".join("- " + r for r in c["global_rules"])
    return (f"أنت «{a['name']}» ({a['title']}) في استوديو يوتيوب لقناة «{c['name']}».\n"
            f"المجال: {c['niche']}. اللغة: {c['language']}. النبرة: {c['tone']}. الجمهور: {c['audience']}.\n"
            f"الفيديو الطويل: {c['long_video']}. الشورتس: {c['shorts']}.\n\nالقواعد العامة:\n{rules}\n\n{a['prompt']}")

# ---------------- Gemini ----------------
def gemini(system, user, max_tokens=8192, json_mode=False, search=False):
    if not KEY: sys.exit("GEMINI_API_KEY غير موجود في Secrets")
    url = f"https://generativelanguage.googleapis.com/v1beta/models/{MODEL}:generateContent"
    def body(use_search):
        b = {"systemInstruction": {"parts": [{"text": system}]},
             "contents": [{"role": "user", "parts": [{"text": user}]}],
             "generationConfig": {"maxOutputTokens": max_tokens}}
        if json_mode: b["generationConfig"]["responseMimeType"] = "application/json"
        if use_search: b["tools"] = [{"google_search": {}}]
        return json.dumps(b).encode()
    use_search = search
    for i in range(6):
        req = urllib.request.Request(url, body(use_search), {"content-type": "application/json", "x-goog-api-key": KEY})
        try:
            with urllib.request.urlopen(req, timeout=300) as r:
                d = json.load(r)
            return "".join(p.get("text", "") for p in d["candidates"][0]["content"]["parts"])
        except urllib.error.HTTPError as e:
            msg = e.read().decode("utf-8", "ignore")
            if use_search and e.code not in (429, 500, 503):
                log("  البحث المدمج غير متاح، المتابعة بدونه:", msg[:120]); use_search = False; continue
            if e.code in (429, 500, 503) and i < 5:
                w = 30 * (i + 1); log(f"  ضغط على الخدمة ({e.code})، انتظار {w}ث"); time.sleep(w); continue
            sys.exit(f"Gemini {e.code}: {msg[:400]}")
        except (urllib.error.URLError, TimeoutError, KeyError, IndexError) as e:
            if i < 5: log("  إعادة محاولة بعد خطأ:", e); time.sleep(10 * (i + 1)); continue
            sys.exit(f"فشل الاتصال بـ Gemini: {e}")

def parse_json(t):
    try: return json.loads(t)
    except Exception:
        m = re.search(r"\{.*\}", t, re.S)
        if m: return json.loads(m.group(0))
        raise

# ---------------- الوسائط ----------------
def run(cmd, cwd=None):
    r = subprocess.run(cmd, cwd=cwd, capture_output=True, text=True)
    if r.returncode: sys.exit("فشل الأمر: " + " ".join(map(str, cmd[:4])) + "\n" + r.stderr[-1500:])
    return r.stdout

def probe(path):
    return float(run(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", str(path)]).strip())

def clean(t):
    t = re.sub(r"\[[^\]]*\]|\([^)]*[A-Za-z][^)]*\)", " ", t)
    t = re.sub(r"[*#_`>|]", " ", t)
    return re.sub(r"\s+", " ", t).strip()

async def _edge(text, path):
    import edge_tts
    await edge_tts.Communicate(text, VOICE, rate=os.environ.get("TTS_RATE", "+0%")).save(str(path))

def tts(text, path):
    try:
        asyncio.run(_edge(text, path))
        if pathlib.Path(path).stat().st_size > 1000: return
    except Exception as e:
        log("  edge-tts فشل، تجربة gTTS:", e)
    from gtts import gTTS
    gTTS(text, lang="ar").save(str(path))

def http_json(url, headers):
    req = urllib.request.Request(url, headers={"User-Agent": "yt-studio", **headers})
    with urllib.request.urlopen(req, timeout=60) as r: return json.load(r)

def download(url, dest):
    req = urllib.request.Request(url, headers={"User-Agent": "yt-studio"})
    with urllib.request.urlopen(req, timeout=180) as r, open(dest, "wb") as f:
        while chunk := r.read(1 << 16): f.write(chunk)

USED = set()
def get_media(keywords, portrait, work, tag):
    """يرجع (النوع, المسار) أو (None, None). مصدر اللقطات: Pexels (مرخصة للاستخدام التجاري)."""
    if not PEXELS: return None, None
    ori = "portrait" if portrait else "landscape"
    target = 1080 if portrait else 1920
    kws = [keywords, " ".join(keywords.split()[:2]), "abstract background"]
    h = {"Authorization": PEXELS}
    for kw in dict.fromkeys(k for k in kws if k.strip()):
        q = urllib.parse.quote(kw)
        try:
            d = http_json(f"https://api.pexels.com/videos/search?query={q}&orientation={ori}&per_page=10", h)
            vids = [v for v in d.get("videos", []) if v["id"] not in USED]
            if vids:
                v = random.choice(vids[:5]); USED.add(v["id"])
                files = [f for f in v["video_files"] if f.get("file_type") == "video/mp4" and f.get("width")]
                f = min(files, key=lambda f: abs(f["width"] - target) + (5000 if f["width"] > 2600 else 0))
                p = work / f"{tag}.mp4"; download(f["link"], p); return "video", p
            d = http_json(f"https://api.pexels.com/v1/search?query={q}&orientation={ori}&per_page=10", h)
            ph = [x for x in d.get("photos", []) if ("p", x["id"]) not in USED]
            if ph:
                x = random.choice(ph[:5]); USED.add(("p", x["id"]))
                p = work / f"{tag}.jpg"; download(x["src"].get("large2x") or x["src"]["large"], p); return "image", p
        except Exception as e:
            log("  Pexels:", e)
    return None, None

def ass_time(t):
    return f"{int(t // 3600)}:{int(t % 3600 // 60):02d}:{t % 60:05.2f}"

def write_ass(path, text, dur, W, H, short):
    fs, mv, n = (70, 330, 5) if short else (56, 70, 8)
    words = text.split(); chunks = [" ".join(words[i:i + n]) for i in range(0, len(words), n)] or [text]
    total = sum(len(c) for c in chunks) or 1
    head = (f"[Script Info]\nScriptType: v4.00+\nPlayResX: {W}\nPlayResY: {H}\nWrapStyle: 0\n\n[V4+ Styles]\n"
            "Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding\n"
            f"Style: Default,Noto Sans Arabic,{fs},&H00FFFFFF,&H000000FF,&H00000000,&H96000000,-1,0,0,0,100,100,0,0,1,4,1,2,70,70,{mv},1\n\n"
            "[Events]\nFormat: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text\n")
    t0, lines = 0.0, []
    for c in chunks:
        d = dur * len(c) / total
        lines.append(f"Dialogue: 0,{ass_time(t0)},{ass_time(t0 + d)},Default,,0,0,0,,{c}")
        t0 += d
    pathlib.Path(path).write_text(head + "\n".join(lines) + "\n", "utf-8")

def build_segment(i, text, audio, dur, kind, media, W, H, short, work):
    write_ass(work / f"s{i}.ass", text, dur, W, H, short)
    vf = f"scale={W}:{H}:force_original_aspect_ratio=increase,crop={W}:{H},setsar=1,fps=30,format=yuv420p,subtitles=s{i}.ass"
    cmd = ["ffmpeg", "-y", "-loglevel", "error"]
    if kind == "video": cmd += ["-stream_loop", "-1", "-i", str(media)]
    elif kind == "image": cmd += ["-loop", "1", "-i", str(media)]
    else: cmd += ["-f", "lavfi", "-i", f"color=c=0x12202E:s={W}x{H}:r=30"]
    seg = work / f"seg{i}.mp4"
    cmd += ["-i", str(audio), "-af", "apad", "-t", f"{dur + 0.35:.2f}", "-vf", vf, "-map", "0:v", "-map", "1:a",
            "-c:v", "libx264", "-preset", "veryfast", "-crf", "23", "-c:a", "aac", "-b:a", "160k", "-ar", "44100", str(seg)]
    run(cmd, cwd=work)
    return seg

def concat(segs, out, work):
    lst = work / "list.txt"
    lst.write_text("".join(f"file '{s.name}'\n" for s in segs), "utf-8")
    run(["ffmpeg", "-y", "-loglevel", "error", "-f", "concat", "-safe", "0", "-i", "list.txt", "-c", "copy", "-movflags", "+faststart", str(out)], cwd=work)

def make_thumb(seg, text, out):
    from PIL import Image, ImageDraw, ImageEnhance, ImageFont
    import arabic_reshaper
    from bidi.algorithm import get_display
    frame = seg.parent / "frame.jpg"
    run(["ffmpeg", "-y", "-loglevel", "error", "-ss", "1", "-i", str(seg), "-frames:v", "1", str(frame)])
    img = Image.open(frame).convert("RGB").resize((1280, 720))
    img = ImageEnhance.Brightness(img).enhance(0.55)
    font_file = subprocess.run(["fc-match", "-f", "%{file}", "Noto Sans Arabic:bold"], capture_output=True, text=True).stdout
    font = ImageFont.truetype(font_file, 130)
    words = text.split(); half = (len(words) + 1) // 2
    lines = [" ".join(words[:half]), " ".join(words[half:])] if len(words) > 2 else [text]
    d = ImageDraw.Draw(img); y = 360 - 75 * len(lines)
    for ln in lines:
        s = get_display(arabic_reshaper.reshape(ln))
        w = d.textlength(s, font=font)
        d.text(((1280 - w) / 2, y), s, font=font, fill="#FFD43B", stroke_width=8, stroke_fill="black")
        y += 160
    img.save(out, quality=92)

# ---------------- رفع يوتيوب (اختياري) ----------------
def youtube_upload(video, meta, thumb):
    cid, sec, rt = (os.environ.get(k) for k in ("YT_CLIENT_ID", "YT_CLIENT_SECRET", "YT_REFRESH_TOKEN"))
    if not (cid and sec and rt): log("رفع يوتيوب: غير مفعّل (لا توجد مفاتيح)."); return
    tok = json.load(urllib.request.urlopen(urllib.request.Request("https://oauth2.googleapis.com/token", urllib.parse.urlencode(
        {"client_id": cid, "client_secret": sec, "refresh_token": rt, "grant_type": "refresh_token"}).encode())))["access_token"]
    meta_body = json.dumps({"snippet": {"title": meta["title"][:100], "description": meta["description"][:4900], "tags": meta.get("tags", [])[:15], "categoryId": "27", "defaultLanguage": "ar"},
                            "status": {"privacyStatus": PRIVACY, "selfDeclaredMadeForKids": False, "containsSyntheticMedia": True}}).encode()
    size = pathlib.Path(video).stat().st_size
    init = urllib.request.Request("https://www.googleapis.com/upload/youtube/v3/videos?uploadType=resumable&part=snippet,status", meta_body,
        {"Authorization": f"Bearer {tok}", "Content-Type": "application/json; charset=UTF-8", "X-Upload-Content-Type": "video/mp4", "X-Upload-Content-Length": str(size)})
    loc = urllib.request.urlopen(init).headers["Location"]
    up = urllib.request.Request(loc, pathlib.Path(video).read_bytes(), {"Content-Type": "video/mp4"}, method="PUT")
    vid = json.load(urllib.request.urlopen(up, timeout=3600))["id"]
    log(f"تم الرفع ({PRIVACY}): https://youtu.be/{vid}")
    if thumb and pathlib.Path(thumb).exists():
        try:
            urllib.request.urlopen(urllib.request.Request(f"https://www.googleapis.com/upload/youtube/v3/thumbnails/set?videoId={vid}",
                pathlib.Path(thumb).read_bytes(), {"Authorization": f"Bearer {tok}", "Content-Type": "image/jpeg"}, method="POST"))
        except Exception as e: log("  تعذّر رفع الصورة المصغرة:", e)

# ---------------- التشغيل ----------------
def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--type", choices=["long", "short"], default="short")
    ap.add_argument("--topic", default="auto")
    a = ap.parse_args(); load()
    short = a.type == "short"; W, H = (1080, 1920) if short else (1920, 1080)
    wf = WF[a.type]; stepagent = {s["id"]: s["agent"] for s in wf["steps"]}
    done_file = HERE / "topics_done.txt"
    topic = a.topic.strip()
    if topic.lower() in ("", "auto"):
        done = done_file.read_text("utf-8") if done_file.exists() else ""
        log("اختيار فكرة تلقائيًا ...")
        t = gemini(system_prompt(AGENTS["trend_scout"]),
            f"اختر فكرة واحدة هي الأقوى لـ{'شورتس' if short else 'فيديو طويل'} في مجال {CHANNEL['niche']}، قابلة للتوثيق وليست مبتذلة.\nلا تكرر هذه المواضيع المنتَجة سابقًا:\n{done or '(لا يوجد)'}\nأخرج JSON فقط: {{\"topic\": \"...\"}}", 2000, json_mode=True)
        topic = parse_json(t)["topic"]
    log("الموضوع:", topic)
    slug = re.sub(r"[^\w]+", "-", topic).strip("-")[:40] or "video"
    out = HERE / "output" / f"{time.strftime('%Y%m%d-%H%M')}-{a.type}-{slug}"
    work = out / "work"; work.mkdir(parents=True, exist_ok=True)

    NOEXTRA = "\n\nأخرج النص النهائي فقط، بدون شرح أو بدائل أو قوائم تعديلات."
    extras = {"script": NOEXTRA, "hook": NOEXTRA, "review": NOEXTRA,
              "gate": "\n\nابدأ ردك بسطر واحد بالصيغة: «القرار: موافق» أو «القرار: موافق بتعديلات» أو «القرار: مرفوض»، ثم الأسباب باختصار."}
    results = {}
    seq = [s["id"] for s in wf["steps"] if s["id"] in ("research", "facts", "script", "hook", "review", "compliance", "gate")]
    for n, sid in enumerate(seq, 1):
        s = next(x for x in wf["steps"] if x["id"] == sid); ag = AGENTS[s["agent"]]
        log(f"[{n}/{len(seq)}] {ag['name']} ...")
        ctx = "\n\n".join(f"### مخرجات {AGENTS[stepagent[i]]['name']}\n{results[i]}" for i in s["uses"] if i in results)
        user = s["task"].replace("{topic}", topic) + extras.get(sid, "") + (f"\n\n--- المدخلات ---\n{ctx}" if ctx else "")
        results[sid] = gemini(system_prompt(ag), user, search=sid in ("research", "facts"))
        (out / f"{n:02d}-{sid}.md").write_text(f"# {ag['name']}\n\n{results[sid]}\n", "utf-8")
    m = re.search(r"القرار\s*[:：]\s*(\S+)", results.get("gate", ""))
    verdict = m.group(1) if m else "غير محدد"
    log("قرار الجودة:", verdict)
    if verdict.startswith("مرفوض"):
        sys.exit("رفض رئيس الجودة الفيديو. راجع الملفات في output/ ثم غيّر الموضوع أو أعد المحاولة.")
    script = results.get("review") or results["hook"]

    log("تقسيم السيناريو إلى مشاهد ...")
    words, mx = ("12 إلى 20", 9) if short else ("30 إلى 45", 45)
    sc = parse_json(gemini(system_prompt(AGENTS["storyboard"]),
        f"حوّل السيناريو النهائي التالي إلى مشاهد. أخرج JSON فقط بالشكل:\n"
        '{"scenes":[{"narration":"...","keywords":"english stock footage words"}]}\n'
        f"القواعد: نص السيناريو يُقسَّم على المشاهد بالترتيب كما هو دون حذف أو إضافة أو تلخيص (تعليق صوتي فقط: احذف العناوين والملاحظات بين الأقواس وأي قوائم تعديلات). كل مشهد {words} كلمة، وعدد المشاهد لا يزيد عن {mx}. "
        "keywords: من 2 إلى 4 كلمات إنجليزية تصف لقطة واقعية شائعة في مكتبات اللقطات المجانية (بلا أسماء أعلام).\n\n--- السيناريو ---\n" + script,
        8192, json_mode=True))["scenes"]
    log(f"عدد المشاهد: {len(sc)}")

    segs = []
    for i, s in enumerate(sc):
        text = clean(s.get("narration", ""))
        if len(text) < 3: continue
        log(f"  مشهد {i + 1}/{len(sc)}")
        audio = work / f"a{i}.mp3"; tts(text, audio); dur = probe(audio)
        kind, media = get_media(s.get("keywords") or "nature", short, work, f"m{i}")
        segs.append(build_segment(i, text, audio, dur, kind, media, W, H, short, work))
    if not segs: sys.exit("لم يتم إنتاج أي مشهد.")
    video = out / "video.mp4"; concat(segs, video, work)
    log(f"المدة النهائية: {probe(video):.0f} ثانية")

    log("بيانات النشر ...")
    meta = parse_json(gemini(system_prompt(AGENTS["seo"]),
        "اعتمادًا على السيناريو التالي أخرج JSON فقط: {\"title\": أفضل عنوان صادق وجذاب, \"description\": وصف 150-250 كلمة بأول سطرين قويين ثم هاشتاغات, "
        "\"tags\": [10 وسوم], \"thumbnail_text\": \"نص من 2 إلى 4 كلمات للصورة المصغرة\"}\n\n" + script, 3000, json_mode=True))
    meta["description"] = meta["description"] + ("\n\n#Shorts" if short else "") + "\n\nاللقطات المرئية: Pexels. التعليق الصوتي مُولَّد بالذكاء الاصطناعي."
    (out / "metadata.json").write_text(json.dumps(meta, ensure_ascii=False, indent=2), "utf-8")
    (out / "script.md").write_text(script, "utf-8")
    thumb = None
    if not short:
        try: thumb = out / "thumbnail.jpg"; make_thumb(segs[0], meta.get("thumbnail_text") or meta["title"][:25], thumb)
        except Exception as e: log("  تعذّرت الصورة المصغرة:", e); thumb = None
    try: youtube_upload(video, meta, thumb)
    except Exception as e: log("  تعذّر الرفع إلى يوتيوب:", e)
    shutil_rm = [p.unlink() for p in work.iterdir()]; work.rmdir()
    with open(done_file, "a", encoding="utf-8") as f: f.write(topic + "\n")
    log("اكتمل. المخرجات:", out)

if __name__ == "__main__":
    main()
