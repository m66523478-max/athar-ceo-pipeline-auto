(() => {
const S = window.STUDIO;
const $ = (s, r = document) => r.querySelector(s);
const agents = Object.fromEntries(S.agents.map(a => [a.id, a]));
const store = {
  get(k, d) { try { const v = localStorage.getItem(k); return v ? JSON.parse(v) : d; } catch (e) { return d; } },
  set(k, v) { try { localStorage.setItem(k, JSON.stringify(v)); } catch (e) {} }
};
let settings = Object.assign({ apiKey: "", model: "claude-sonnet-4-6", name: S.channel.name, niche: S.channel.niche, tone: S.channel.tone, language: S.channel.language }, store.get("settings", {}));
let chat = store.get("chat", []);
let project = store.get("project", null);
let abort = null;

/* ---------- أدوات ---------- */
const esc = s => s.replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;");
const inline = s => s.replace(/`([^`]+)`/g, "<code>$1</code>").replace(/\*\*([^*]+)\*\*/g, "<strong>$1</strong>");
function md(t) {
  const L = esc(t).split("\n"); let h = "", list = null, code = false, tbl = false;
  const close = () => { if (list) { h += `</${list}>`; list = null; } if (tbl) { h += "</table></div>"; tbl = false; } };
  for (const l of L) {
    let m;
    if (l.trim().startsWith("```")) { if (code) { h += "</pre>"; code = false; } else { close(); h += "<pre>"; code = true; } continue; }
    if (code) { h += l + "\n"; continue; }
    if (/^\s*\|.*\|\s*$/.test(l)) {
      if (/^[\s|:\-]+$/.test(l)) continue;
      const cells = l.trim().replace(/^\||\|$/g, "").split("|").map(c => inline(c.trim()));
      if (!tbl) { close(); h += '<div class="tw"><table>'; tbl = true; h += "<tr>" + cells.map(c => `<th>${c}</th>`).join("") + "</tr>"; }
      else h += "<tr>" + cells.map(c => `<td>${c}</td>`).join("") + "</tr>";
      continue;
    }
    if (tbl) close();
    if ((m = l.match(/^(#{1,4})\s+(.*)/))) { close(); const n = Math.min(m[1].length + 2, 5); h += `<h${n}>${inline(m[2])}</h${n}>`; continue; }
    if ((m = l.match(/^\s*[-*•]\s+(.*)/))) { if (list !== "ul") { close(); h += "<ul>"; list = "ul"; } h += `<li>${inline(m[1])}</li>`; continue; }
    if ((m = l.match(/^\s*\d+[.)]\s+(.*)/))) { if (list !== "ol") { close(); h += "<ol>"; list = "ol"; } h += `<li>${inline(m[1])}</li>`; continue; }
    if (!l.trim()) { close(); continue; }
    if (/^---+$/.test(l.trim())) { close(); h += "<hr>"; continue; }
    close(); h += `<p>${inline(l)}</p>`;
  }
  close(); if (code) h += "</pre>";
  return h;
}

/* ---------- الموجّهات ---------- */
function systemPrompt(a) {
  const rules = S.channel.global_rules.map(r => "- " + r).join("\n");
  let p = `أنت «${a.name}» (${a.title}) في استوديو يوتيوب لقناة «${settings.name}».\nالمجال: ${settings.niche}. اللغة: ${settings.language}. النبرة: ${settings.tone}. الجمهور: ${S.channel.audience}.\nالفيديو الطويل: ${S.channel.long_video}. الشورتس: ${S.channel.shorts}.\n\nالقواعد العامة:\n${rules}\n\n${a.prompt}`;
  if (a.id === "manager") {
    p += "\n\nفريقك:\n" + S.agents.filter(x => x.id !== "manager").map(x => `- ${x.name} (${x.title}) — ${agents[x.reports_to].name}: ${x.mission}`).join("\n");
    p += "\n\nخطوط الإنتاج المتاحة: long (فيديو طويل) و short (شورتس). كل خط يمر على البحث ثم التدقيق ثم الكتابة ثم المراجعة والامتثال ثم المشاهد والصوت والمونتاج ثم العناوين والصورة والوصف ثم الجدولة ثم بوابة الجودة.";
    if (project) {
      const r = project.results || {};
      p += `\n\nآخر مشروع منتَج: (${project.type}) «${project.topic}».\nالسيناريو النهائي (مقتطف):\n${(r.review || r.hook || "").slice(0, 5000)}\nالعناوين:\n${(r.titles || "").slice(0, 1500)}\nقرار الجودة:\n${(r.gate || "").slice(0, 1200)}`;
    }
  }
  return p;
}
async function claude(system, messages, maxTokens, signal) {
  if (!settings.apiKey) throw new Error("أضف مفتاح Anthropic API من الإعدادات أولًا.");
  const res = await fetch("https://api.anthropic.com/v1/messages", {
    method: "POST", signal,
    headers: { "content-type": "application/json", "x-api-key": settings.apiKey, "anthropic-version": "2023-06-01", "anthropic-dangerous-direct-browser-access": "true" },
    body: JSON.stringify({ model: settings.model, max_tokens: maxTokens, system, messages })
  });
  const data = await res.json().catch(() => ({}));
  if (!res.ok) throw new Error((data.error && data.error.message) || `خطأ ${res.status}`);
  return data.content.map(b => b.text || "").join("");
}

/* ---------- التبويبات ---------- */
function showTab(name) {
  document.querySelectorAll(".tab").forEach(t => t.classList.toggle("active", t.id === "tab-" + name));
  document.querySelectorAll(".tabs button").forEach(b => b.setAttribute("aria-selected", b.dataset.tab === name));
}
document.querySelectorAll(".tabs button").forEach(b => b.onclick = () => showTab(b.dataset.tab));

/* ---------- محادثة المدير ---------- */
const box = $("#messages");
const TAG = /\[\[PRODUCE:(long|short)\|([^\]]+)\]\]/;
function bubble(m) {
  const d = document.createElement("div");
  if (m.role === "user") { d.className = "msg user"; d.textContent = m.content; }
  else {
    d.className = "msg bot" + (m.err ? " err" : "");
    const t = TAG.exec(m.content);
    d.innerHTML = '<div class="who">المدير العام</div>' + md(m.content.replace(TAG, "").trim());
    if (t) {
      const b = document.createElement("button");
      b.className = "primary action";
      b.textContent = `ابدأ الإنتاج: ${t[1] === "long" ? "فيديو طويل" : "شورتس"} — ${t[2]}`;
      b.onclick = () => runPipeline(t[1], t[2].trim());
      d.appendChild(b);
    }
  }
  box.appendChild(d);
  box.scrollTop = box.scrollHeight;
  return d;
}
function renderChat() {
  box.innerHTML = "";
  if (!chat.length) bubble({ role: "assistant", content: `أهلًا بك. أنا المدير العام لاستوديو «${settings.name}». أنت تتحدث معي وحدي، وأنا أتولى الفريق كله من الباحثين إلى المونتاج والنشر.\n\nأخبرني ما هدفك هذا الأسبوع، أو اطلب مني أفكارًا، وعندما توافق على فكرة سأطلق خط الإنتاج.` });
  chat.forEach(bubble);
  $("#chips").style.display = chat.length ? "none" : "flex";
}
function apiMessages() {
  const m = chat.filter(x => !x.err).slice(-30).map(x => ({ role: x.role, content: x.content }));
  if (!m.length || m[0].role !== "user") m.unshift({ role: "user", content: "(بدء الجلسة)" });
  return m;
}
async function send(text) {
  text = (text || $("#input").value).trim();
  if (!text) return;
  $("#input").value = ""; autosize();
  chat.push({ role: "user", content: text });
  bubble(chat[chat.length - 1]);
  $("#chips").style.display = "none";
  const wait = bubble({ role: "assistant", content: "…" });
  $("#send").disabled = true;
  try {
    const out = await claude(systemPrompt(agents.manager), apiMessages(), 4096);
    chat.push({ role: "assistant", content: out });
  } catch (e) {
    chat.push({ role: "assistant", content: "تعذّر الاتصال: " + e.message, err: true });
    if (!settings.apiKey) openSettings();
  }
  $("#send").disabled = false;
  store.set("chat", chat.slice(-60));
  renderChat();
}
$("#send").onclick = () => send();
$("#input").addEventListener("keydown", e => { if (e.key === "Enter" && !e.shiftKey) { e.preventDefault(); send(); } });
function autosize() { const t = $("#input"); t.style.height = "auto"; t.style.height = Math.min(t.scrollHeight, 140) + "px"; }
$("#input").addEventListener("input", autosize);
["اقترح عليّ 5 أفكار لفيديوهات هذا الأسبوع", "ضع لي خطة محتوى أسبوعية (طويل + شورتس)", "اشرح لي كيف يعمل فريقك"].forEach(t => {
  const b = document.createElement("button"); b.textContent = t; b.onclick = () => send(t); $("#chips").appendChild(b);
});

/* ---------- خط الإنتاج ---------- */
const stepsBox = $("#steps");
function stepEl(s, n) {
  const d = document.createElement("details"); d.className = "step"; d.id = "step-" + s.id;
  d.innerHTML = `<summary><span class="st"></span><span><b>${n}. ${agents[s.agent].name}</b><br><small>${agents[s.agent].title}</small></span></summary><div class="body"></div>`;
  return d;
}
async function runPipeline(type, topic) {
  if (abort) return;
  if (!settings.apiKey) { openSettings(); return; }
  showTab("produce");
  $("#pType").value = type; $("#pTopic").value = topic;
  const wf = S.workflows[type], results = {};
  stepsBox.innerHTML = ""; wf.steps.forEach((s, i) => stepsBox.appendChild(stepEl(s, i + 1)));
  abort = new AbortController();
  $("#pStart").disabled = true; $("#pStop").disabled = false; $("#pDownload").disabled = true;
  let ok = true;
  for (let i = 0; i < wf.steps.length; i++) {
    const s = wf.steps[i], el = $("#step-" + s.id), ag = agents[s.agent];
    el.classList.add("run"); $("#pStatus").textContent = `الخطوة ${i + 1} من ${wf.steps.length}: ${ag.name} يعمل الآن…`;
    const all = s.uses[0] === "*", ids = all ? Object.keys(results) : s.uses;
    const ctx = ids.filter(id => results[id]).map(id => {
      const w = wf.steps.find(x => x.id === id);
      return `### مخرجات ${agents[w.agent].name}\n${all ? results[id].slice(0, 1500) : results[id]}`;
    }).join("\n\n");
    const user = s.task.replace("{topic}", topic) + (ctx ? `\n\n--- المدخلات ---\n${ctx}` : "");
    try {
      const text = await claude(systemPrompt(ag), [{ role: "user", content: user }], 8000, abort.signal);
      results[s.id] = text;
      el.querySelector(".body").innerHTML = md(text);
      el.classList.remove("run"); el.classList.add("done");
      project = { type, topic, results }; store.set("project", project);
    } catch (e) {
      el.classList.remove("run"); el.classList.add("fail");
      el.querySelector(".body").textContent = e.name === "AbortError" ? "تم الإيقاف." : "فشلت الخطوة: " + e.message;
      el.open = true; ok = false; break;
    }
  }
  abort = null;
  $("#pStart").disabled = false; $("#pStop").disabled = true;
  $("#pDownload").disabled = !Object.keys(results).length;
  $("#pStatus").textContent = ok ? "اكتمل الإنتاج. تقرير المدير أضيف إلى المحادثة." : "توقف خط الإنتاج. يمكنك إعادة المحاولة.";
  if (ok && results.report) {
    chat.push({ role: "assistant", content: `**تقرير الإنتاج: ${topic}**\n\n${results.report}` });
    store.set("chat", chat.slice(-60)); renderChat();
    const r = $("#step-report"); if (r) r.open = true;
  }
}
$("#pStart").onclick = () => { const t = $("#pTopic").value.trim(); if (!t) { $("#pTopic").focus(); return; } runPipeline($("#pType").value, t); };
$("#pStop").onclick = () => abort && abort.abort();
$("#pDownload").onclick = () => {
  if (!project) return;
  const wf = S.workflows[project.type];
  const txt = `# ${project.topic}\n\n` + wf.steps.filter(s => project.results[s.id]).map((s, i) => `## ${i + 1}. ${agents[s.agent].name}\n\n${project.results[s.id]}`).join("\n\n---\n\n");
  const a = document.createElement("a");
  a.href = URL.createObjectURL(new Blob([txt], { type: "text/markdown;charset=utf-8" }));
  a.download = `${project.type}-${project.topic.slice(0, 30).replace(/\s+/g, "-")}.md`; a.click();
};
if (project && project.results) {
  const wf = S.workflows[project.type];
  $("#pType").value = project.type; $("#pTopic").value = project.topic;
  wf.steps.forEach((s, i) => { const el = stepEl(s, i + 1); stepsBox.appendChild(el); if (project.results[s.id]) { el.classList.add("done"); el.querySelector(".body").innerHTML = md(project.results[s.id]); } });
  $("#pDownload").disabled = false; $("#pStatus").textContent = "آخر مشروع محفوظ في المتصفح.";
}

/* ---------- الهيكل التنظيمي ---------- */
function node(a) {
  const d = document.createElement("details"); d.className = "node l" + a.level;
  d.innerHTML = `<summary><b>${a.name}</b><span>${a.title}</span></summary><div class="info"><p>${a.mission}</p><b>المسؤوليات</b><ul>${a.tasks.map(t => `<li>${t}</li>`).join("")}</ul><b>المخرجات</b><p>${a.deliverable}</p></div>`;
  return d;
}
const org = $("#org");
org.appendChild(node(agents.manager));
S.agents.filter(a => a.level === 2).forEach(h => {
  const d = document.createElement("div"); d.className = "dept"; d.appendChild(node(h));
  const w = document.createElement("div"); w.className = "workers";
  S.agents.filter(a => a.reports_to === h.id).forEach(x => w.appendChild(node(x)));
  d.appendChild(w); org.appendChild(d);
});

/* ---------- الإعدادات ---------- */
const dlg = $("#settings");
function openSettings() {
  $("#sKey").value = settings.apiKey; $("#sModel").value = settings.model; $("#sName").value = settings.name;
  $("#sNiche").value = settings.niche; $("#sTone").value = settings.tone; $("#sLang").value = settings.language;
  dlg.showModal();
}
$("#openSettings").onclick = openSettings;
$("#sSave").onclick = () => {
  settings = { apiKey: $("#sKey").value.trim(), model: $("#sModel").value.trim() || "claude-sonnet-4-6", name: $("#sName").value.trim() || S.channel.name, niche: $("#sNiche").value.trim(), tone: $("#sTone").value.trim(), language: $("#sLang").value.trim() };
  store.set("settings", settings); $("#brandName").textContent = settings.name; renderChat();
};
$("#sClear").onclick = () => { chat = []; project = null; store.set("chat", []); store.set("project", null); location.reload(); };

$("#brandName").textContent = settings.name;
renderChat();
})();
