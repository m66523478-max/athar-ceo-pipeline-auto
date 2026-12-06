#!/usr/bin/env python3
"""تشغيل خط الإنتاج من سطر الأوامر (بدون أي مكتبات خارجية).
مثال:  export ANTHROPIC_API_KEY=sk-ant-...
       python pipeline/run.py --type long --topic "لغز سفينة ماري سيليست"
المخرجات تُحفظ في output/<الموضوع>/"""
import argparse, json, os, pathlib, re, sys, time, urllib.request, urllib.error

ROOT = pathlib.Path(__file__).resolve().parent.parent
API = "https://api.anthropic.com/v1/messages"

def load(name):
    return json.loads((ROOT / "system" / name).read_text("utf-8"))

def system_prompt(agent, channel):
    rules = "\n".join("- " + r for r in channel["global_rules"])
    return (f"أنت «{agent['name']}» ({agent['title']}) في استوديو يوتيوب لقناة «{channel['name']}».\n"
            f"المجال: {channel['niche']}. اللغة: {channel['language']}. النبرة: {channel['tone']}. الجمهور: {channel['audience']}.\n"
            f"الفيديو الطويل: {channel['long_video']}. الشورتس: {channel['shorts']}.\n\nالقواعد العامة:\n{rules}\n\n{agent['prompt']}")

def call(key, model, system, user, max_tokens=8000):
    body = json.dumps({"model": model, "max_tokens": max_tokens, "system": system,
                       "messages": [{"role": "user", "content": user}]}).encode()
    req = urllib.request.Request(API, body, {"content-type": "application/json", "x-api-key": key, "anthropic-version": "2023-06-01"})
    for attempt in range(3):
        try:
            with urllib.request.urlopen(req, timeout=300) as r:
                data = json.load(r)
            return "".join(b.get("text", "") for b in data["content"])
        except urllib.error.HTTPError as e:
            msg = e.read().decode("utf-8", "ignore")
            if e.code in (429, 500, 529) and attempt < 2:
                time.sleep(5 * (attempt + 1)); continue
            sys.exit(f"خطأ من الواجهة {e.code}: {msg}")

def main():
    p = argparse.ArgumentParser()
    p.add_argument("--type", choices=["long", "short"], required=True)
    p.add_argument("--topic", required=True)
    p.add_argument("--model", default=os.environ.get("CLAUDE_MODEL", "claude-sonnet-4-6"))
    a = p.parse_args()
    key = os.environ.get("ANTHROPIC_API_KEY") or sys.exit("ضع المفتاح في المتغير ANTHROPIC_API_KEY")

    agents = {x["id"]: x for x in load("agents.json")}
    channel = load("channel.json")
    wf = load("workflows.json")[a.type]
    slug = re.sub(r"[^\w\u0600-\u06FF]+", "-", a.topic).strip("-")[:50] or "video"
    out = ROOT / "output" / f"{time.strftime('%Y%m%d')}-{a.type}-{slug}"
    out.mkdir(parents=True, exist_ok=True)

    results = {}
    for n, s in enumerate(wf["steps"], 1):
        ag = agents[s["agent"]]
        print(f"[{n}/{len(wf['steps'])}] {ag['name']} ...", flush=True)
        ids = list(results) if s["uses"] == ["*"] else s["uses"]
        limit = 1500 if s["uses"] == ["*"] else 100000
        ctx = "\n\n".join(f"### مخرجات {agents[wf_id_agent(wf, i)]['name']}\n{results[i][:limit]}" for i in ids)
        user = s["task"].replace("{topic}", a.topic) + (f"\n\n--- المدخلات ---\n{ctx}" if ctx else "")
        text = call(key, a.model, system_prompt(ag, channel), user)
        results[s["id"]] = text
        (out / f"{n:02d}-{s['id']}-{ag['id']}.md").write_text(f"# {ag['name']}\n\n{text}\n", "utf-8")
    (out / "00-التقرير-النهائي.md").write_text(results["report"], "utf-8")
    print("اكتمل. المخرجات في:", out)

def wf_id_agent(wf, step_id):
    return next(s["agent"] for s in wf["steps"] if s["id"] == step_id)

if __name__ == "__main__":
    main()
