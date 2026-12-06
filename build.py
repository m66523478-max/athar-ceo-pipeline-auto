#!/usr/bin/env python3
"""يولّد ملفات agents/*.md و docs/ORG_CHART.md و assets/registry.js من system/*.json
شغّله بعد أي تعديل على system/: python tools/build.py"""
import json, pathlib

ROOT = pathlib.Path(__file__).resolve().parent.parent
agents = json.loads((ROOT / "system/agents.json").read_text("utf-8"))
workflows = json.loads((ROOT / "system/workflows.json").read_text("utf-8"))
channel = json.loads((ROOT / "system/channel.json").read_text("utf-8"))
by_id = {a["id"]: a for a in agents}
LEVEL = {1: "المدير", 2: "رئيس قسم", 3: "موظف"}

# 1) ملف لكل موظف
out = ROOT / "agents"
out.mkdir(exist_ok=True)
for old in out.glob("*.md"):
    old.unlink()
for i, a in enumerate(agents, 1):
    boss = by_id[a["reports_to"]]["name"] if a["reports_to"] else "صاحب القناة (المدير فقط يتواصل معه)"
    team = [x["name"] for x in agents if x["reports_to"] == a["id"]]
    lines = [f"# {a['name']}", "",
             f"- **المسمى:** {a['title']}", f"- **المستوى:** {LEVEL[a['level']]}",
             f"- **القسم:** {a['dept']}", f"- **يرفع تقريره إلى:** {boss}"]
    if team:
        lines.append("- **يشرف على:** " + "، ".join(team))
    lines += ["", "## المهمة", a["mission"], "", "## المسؤوليات"] + [f"- {t}" for t in a["tasks"]]
    lines += ["", "## المخرجات", a["deliverable"], "", "## التعليمات (System Prompt)", "```", a["prompt"], "```", ""]
    (out / f"{i:02d}-{a['id']}.md").write_text("\n".join(lines), "utf-8")

# 2) الهيكل التنظيمي
def tree(pid, depth):
    res = []
    for a in agents:
        if a["reports_to"] == pid:
            res.append("  " * depth + f"- **{a['name']}** — {a['title']}")
            res += tree(a["id"], depth + 1)
    return res
org = ["# الهيكل التنظيمي", "", "صاحب القناة ⟵ (يتحدث مع المدير فقط)", "", "- **المدير العام** — مدير الاستوديو"] + tree("manager", 1) + [""]
org += ["## خطوط الإنتاج", ""]
for k, w in workflows.items():
    org.append(f"### {w['name']} (`{k}`)")
    for n, s in enumerate(w["steps"], 1):
        org.append(f"{n}. {by_id[s['agent']]['name']} — {s['task']}")
    org.append("")
(ROOT / "docs/ORG_CHART.md").write_text("\n".join(org), "utf-8")

# 3) ملف البيانات للواجهة (يعمل حتى بدون خادم)
js = "window.STUDIO = " + json.dumps({"agents": agents, "workflows": workflows, "channel": channel}, ensure_ascii=False, indent=1) + ";\n"
(ROOT / "assets/registry.js").write_text(js, "utf-8")
print(f"تم: {len(agents)} موظف، {len(workflows)} خط إنتاج")
