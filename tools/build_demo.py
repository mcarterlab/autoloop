#!/usr/bin/env python3
"""Render `docs/index.html` from `demo/capture.json` — the demo page is built, not typed.

Every line, every file, every prompt on the page comes out of the capture. This
script has no content of its own except the prose around the widget, so the page
cannot say something the engine did not do.

    python tools/build_demo.py            # write docs/index.html
    python tools/build_demo.py --check    # exit 1 if the page on disk is stale

`--check` is the gate: it rebuilds in memory and compares bytes, so a capture that
was re-recorded without a rebuild, or a page edited by hand, fails loudly.
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
CAPTURE = REPO / "demo" / "capture.json"
PAGE = REPO / "docs" / "index.html"

PAGE_TMPL = """<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>autoloop — the gate refuses, then it says why</title>
<meta name="description" content="A file-based build loop that hands queued tasks to a model, runs your gate, and refuses to advance until the result proves itself. This page replays a real run.">
<meta property="og:title" content="autoloop">
<meta property="og:description" content="A build loop that refuses to advance until the result proves itself. Watch a real run: refused, then passed.">
<style>
  :root{
    --bg:#0e1116; --panel:#12161d; --line:#232a33; --rule:#171d24;
    --ink:#d7dde5; --ink-2:#9fb0c3; --muted:#7d8894; --accent:#4f8ef7;
    --ok:#8fd6a2; --bad:#f0a08d; --warn:#d0604a;
    --mono:ui-monospace,SFMono-Regular,"SF Mono",Menlo,Consolas,monospace;
  }
  *{box-sizing:border-box}
  body{margin:0;background:var(--bg);color:var(--ink);font:15px/1.65 var(--mono);-webkit-text-size-adjust:100%}
  a{color:var(--accent);text-decoration:none}
  a:hover{text-decoration:underline;text-underline-offset:3px}
  .sheet{max-width:1000px;margin:0 auto;padding:28px 24px 80px}
  .mast{display:flex;justify-content:space-between;align-items:baseline;gap:16px;flex-wrap:wrap;
        border-bottom:1px solid var(--line);padding-bottom:10px;
        font-size:11px;letter-spacing:.18em;text-transform:uppercase;color:var(--muted)}
  .mast .r a{letter-spacing:.08em}
  h1{font-size:clamp(30px,5vw,46px);line-height:1.1;letter-spacing:-.01em;margin:34px 0 14px;font-weight:600}
  h1 em{font-style:normal;color:var(--accent)}
  .lede{max-width:64ch;color:var(--ink-2);margin:0 0 8px}
  .lede b{color:var(--ink);font-weight:600}
  h2{font-size:11px;letter-spacing:.2em;text-transform:uppercase;color:var(--muted);
     font-weight:600;margin:44px 0 12px;border-bottom:1px solid var(--rule);padding-bottom:6px}
  .figure{display:block;margin:26px 0 6px;border:1px solid var(--line);border-radius:8px;overflow:hidden;background:#0b0e13}
  .figure img{display:block;width:100%;height:auto}
  .cap{color:var(--muted);font-size:11px;letter-spacing:.06em;margin:8px 0 0}
  .demo{background:var(--panel);border:1px solid var(--line);border-radius:8px;overflow:hidden}
  .tabs{display:flex;flex-wrap:wrap;gap:1px;background:var(--line);border-bottom:1px solid var(--line)}
  .tabs button{flex:1 1 220px;background:var(--panel);border:0;color:var(--ink-2);
    font:inherit;font-size:12px;padding:10px 12px;cursor:pointer;text-align:left}
  .tabs button[aria-selected="true"]{color:var(--ink);box-shadow:inset 0 -2px 0 var(--accent)}
  .tabs button:hover{color:var(--ink)}
  .bar{display:flex;flex-wrap:wrap;gap:10px;align-items:center;padding:10px 12px;
       border-bottom:1px solid var(--rule);font-size:12px;color:var(--muted)}
  .bar .sp{flex:1}
  button.go{background:#17304f;border:1px solid #2c5b96;color:#dce8fb;font:inherit;font-size:12px;
    padding:6px 12px;border-radius:4px;cursor:pointer}
  button.go:hover{background:#1d3c63}
  button.go:disabled{opacity:.45;cursor:default}
  button.ghost{background:transparent;border:1px solid var(--line);color:var(--ink-2);
    font:inherit;font-size:12px;padding:6px 12px;border-radius:4px;cursor:pointer}
  button.ghost:hover{border-color:var(--accent);color:var(--ink)}
  .grid{display:grid;grid-template-columns:1.25fr .95fr;min-height:320px}
  @media (max-width:820px){.grid{grid-template-columns:1fr}}
  .term{margin:0;padding:14px 16px;min-height:320px;max-height:420px;overflow:auto;
        white-space:pre-wrap;word-break:break-word;font-size:12.5px;line-height:1.55;color:#bcd0e4;
        border-right:1px solid var(--rule)}
  @media (max-width:820px){.term{border-right:0;border-bottom:1px solid var(--rule)}}
  .term .ts{color:#5d6b7a}
  .term .run{color:#8fd6ff}
  .term .ok{color:var(--ok)}
  .term .bad{color:var(--bad)}
  .term .dim{color:var(--muted)}
  .side{display:flex;flex-direction:column;min-height:320px}
  .sidetabs{display:flex;gap:1px;background:var(--line);border-bottom:1px solid var(--rule)}
  .side h3,.side .pick{margin:0;font-size:11px;letter-spacing:.14em;text-transform:uppercase;color:var(--muted);font-weight:600}
  .files{display:flex;flex-wrap:wrap;gap:1px;background:var(--rule);padding:0}
  .files button{background:var(--panel);border:0;color:var(--ink-2);font:inherit;font-size:11.5px;
    padding:7px 10px;cursor:pointer;text-align:left}
  .files button[aria-selected="true"]{color:var(--ink);box-shadow:inset 0 -2px 0 var(--accent)}
  .files button:hover{color:var(--ink)}
  .body{flex:1;padding:12px 14px;overflow:auto;max-height:380px}
  pre.file{margin:0;white-space:pre-wrap;word-break:break-word;font-size:12px;line-height:1.5;color:#bcd0e4}
  pre.file.verdict{color:var(--bad)}
  pre.prompt{color:#c9d6e4}
  mark{background:rgba(240,160,141,.18);color:#ffd9cf;border-radius:2px;padding:0 2px}
  .foot{display:flex;flex-wrap:wrap;gap:16px;padding:9px 12px;border-top:1px solid var(--rule);
        font-size:11px;color:var(--muted)}
  .foot b{color:var(--ink-2);font-weight:500}
  .note{color:var(--muted);font-size:12px;max-width:78ch;margin-top:10px}
  .note code,code{background:#0b0e13;border:1px solid var(--line);border-radius:4px;padding:1px 5px;font-size:12px}
  pre.cmd{background:#0b0e13;border:1px solid var(--line);border-radius:8px;padding:14px 16px;
          overflow:auto;font-size:12.5px;color:#bcd0e4;margin:0}
  ul.rules{list-style:none;padding:0;margin:0;max-width:78ch}
  ul.rules li{padding:8px 0 8px 18px;border-bottom:1px solid var(--rule);position:relative;color:var(--ink-2)}
  ul.rules li:before{content:"—";position:absolute;left:0;color:var(--muted)}
  ul.rules b{color:var(--ink);font-weight:600}
  footer{margin-top:52px;border-top:1px solid var(--line);padding-top:12px;
         font-size:11px;color:var(--muted);display:flex;justify-content:space-between;gap:12px;flex-wrap:wrap}
</style>
</head>
<body>
<div class="sheet">

  <div class="mast">
    <span>autoloop · experimental · one behaviour per commit</span>
    <span class="r"><a href="https://github.com/mcarterlab/autoloop">source ↗</a></span>
  </div>

  <h1>The gate refuses.<br><em>Then it says why.</em></h1>
  <p class="lede">A file-and-folder loop that hands a queued task to a model, writes what comes back,
  and <b>will not advance until the result passes your gate</b> — a refusal rides into the next attempt
  instead of being lost, and a unit that keeps failing is stopped rather than burning the night.</p>

  <a class="figure" href="#demo" title="jump to the run"><img src="run-feedback.svg" alt="A terminal: the gate refuses attempt one, its verdict rides into attempt two, which passes."></a>
  <p class="cap">examples/feedback, captured on the author's machine — the same run the widget below replays</p>

  <h2 id="demo">Watch one, start to finish</h2>
  <div class="demo">
    <div class="tabs" role="tablist" id="tabs"></div>
    <div class="bar">
      <button class="go" id="play">▶ run the loop</button>
      <button class="ghost" id="step">⟩ one task</button>
      <button class="ghost" id="reset">↺ reset</button>
      <span class="sp"></span>
      <span id="status">ready — pick a project above</span>
    </div>
    <div class="grid">
      <pre class="term" id="term"><span class="ts">the terminal: every line below is one the loop printed, kept in order.</span></pre>
      <div class="side">
        <div class="sidetabs" role="tablist" id="sidetabs"></div>
        <div class="files" id="files" role="tablist"></div>
        <div class="body"><pre class="file" id="filebody"></pre></div>
      </div>
    </div>
    <div class="foot">
      <span><b>project</b> <span id="f-root">—</span></span>
      <span><b>task</b> <span id="f-task">—</span></span>
      <span><b>verdict</b> <span id="f-verdict">—</span></span>
      <span><b>attempt</b> <span id="f-attempt">—</span></span>
    </div>
  </div>
  <p class="note">This is a <b>playback of a committed recording</b> — <code>demo/capture.json</code>, taken by
  <code>tools/capture_demo.py</code> from a real run of the shipped examples against the in-process stub endpoint:
  no model, no network. The engine is not running in your browser, and this page will not pretend it is.
  Reproduce the recording yourself:</p>
  <pre class="cmd">git clone https://github.com/mcarterlab/autoloop &amp;&amp; cd autoloop
python -m autoloop.watcher --root examples/feedback --mock examples/feedback/mock.py</pre>

  <h2>What you are looking at</h2>
  <ul class="rules">
    <li><b>The queue is a file.</b> <code>next.md</code> holds <code>## TASK</code> sections. The loop takes the top
      one, and only removes it when the gate passes — so a refusal costs a retry, not a lost unit.</li>
    <li><b>The gate is yours.</b> An ordinary command, run with no shell in the project directory. Exit 0 accepts;
      anything else refuses. The harness never decides what "good" means.</li>
    <li><b>The refusal is fed forward.</b> The gate's own sentence is written to <code>artifacts/VERIFY.md</code>
      and injected into the next attempt's prompt — <code>FAILED LAST TIME</code> in the prompt pane is that, not a
      figure of speech. It is the difference between retrying and <em>learning</em>.</li>
    <li><b>The ceiling stops it.</b> Three refusals in a row write <code>BLOCKED.md</code> and the project pauses
      with its task still queued: fix the unit (or the gate), delete the marker, carry on.</li>
  </ul>

  <h2>What this is not</h2>
  <ul class="rules">
    <li><b>Not a daemon.</b> One process drains the queues it finds and exits. Schedule it. A run takes the
      project's <code>watcher.lock</code> for its turn, so overlapping ticks skip rather than race.</li>
    <li><b>Not a sandbox.</b> The gate is a command you configure; run the loop as a user you would let edit
      those files anyway.</li>
    <li><b>Not clever about the model.</b> One prompt, one reply, one artifact block, one verdict. No agentic
      tool use, no retrieval.</li>
    <li><b>Not finished.</b> Pre-1.0, and it says so. Pin a commit if you build on it.</li>
  </ul>

  <footer>
    <span>docs: <a href="https://github.com/mcarterlab/autoloop/blob/main/docs/first-project.md">first project</a> ·
      <a href="https://github.com/mcarterlab/autoloop/blob/main/docs/config.md">config</a> ·
      <a href="https://github.com/mcarterlab/autoloop/blob/main/docs/troubleshooting.md">troubleshooting</a></span>
    <span>page built from <code>demo/capture.json</code> by <code>tools/build_demo.py</code></span>
  </footer>
</div>

<script id="capture" type="application/json">%%DATA%%</script>
<script>
(() => {
  "use strict";
  const data = JSON.parse(document.getElementById("capture").textContent);
  const $ = id => document.getElementById(id);
  const term = $("term"), filesBox = $("files"), fileBody = $("filebody");
  const tabs = $("tabs"), sideTabs = $("sidetabs");

  let chapter = 0, stepIndex = 0, playing = false, timer = null, side = "files", picked = null;

  const esc = s => s.replace(/[&<>]/g, c => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;" }[c]));

  function lineClass(text) {
    if (/GATE exit 0|: done —|task\\(s\\) run/.test(text)) return "ok";
    if (/GATE exit 1|FAILED \\(|BLOCKED/.test(text)) return "bad";
    if (/: running —|: wrote \\[|: RUN \\[/.test(text)) return "run";
    if (/mock endpoint/.test(text)) return "dim";
    return "";
  }
  function renderLine(text) {
    const m = text.match(/^(\\[\\d{4}-\\d\\d-\\d\\d \\d\\d:\\d\\d:\\d\\d\\] )(.*)$/);
    if (m) return '<span class="ts">' + esc(m[1]) + "</span><span class=\\"" + lineClass(m[2]) + "\\">" + esc(m[2]) + "</span>";
    return '<span class="' + lineClass(text) + '">' + esc(text) + "</span>";
  }

  function chapters() { return data.chapters; }
  function current() { return chapters()[chapter]; }

  function paintTabs() {
    tabs.innerHTML = chapters().map((c, i) =>
      '<button role="tab" aria-selected="' + (i === chapter) + '" data-i="' + i + '">' + esc(c.title) + "</button>").join("");
    sideTabs.innerHTML = ["files", "prompt"].map(s =>
      '<button role="tab" aria-selected="' + (side === s) + '" data-side="' + s + '">' +
      (s === "files" ? "the project on disk" : "what the model was sent") + "</button>").join("");
  }

  function stepNow() { return current().steps[stepIndex]; }

  function changedFiles(prev, now) {
    const out = [];
    const keys = new Set([...Object.keys(prev || {}), ...Object.keys(now || {})]);
    for (const k of keys) if ((prev || {})[k] !== (now || {})[k]) out.push(k);
    return out;
  }

  function renderFiles() {
    const steps = current().steps;
    const now = steps[stepIndex].files || {};
    const prev = stepIndex > 0 ? steps[stepIndex - 1].files : null;
    const changed = new Set(changedFiles(prev, now));
    const names = Object.keys(now).sort();
    if (!picked || !(picked in now)) {
      picked = names.find(n => changed.has(n)) || names[0] || null;
    }
    filesBox.innerHTML = names.map(n =>
      '<button role="tab" aria-selected="' + (n === picked) + '" data-f="' + esc(n) + '">' +
      esc(n) + (changed.has(n) ? " ·" : "") + "</button>").join("") ||
      '<button disabled>no files yet</button>';
    const text = picked ? now[picked] : "(nothing here yet)";
    fileBody.className = "file" + (picked === "artifacts/VERIFY.md" ? " verdict" : "");
    fileBody.textContent = text;
  }

  function renderPrompt() {
    const prompt = stepNow().prompt;
    if (!prompt) { fileBody.className = "file"; fileBody.textContent = "(no model call in this step)"; return; }
    const msgs = prompt.messages || [];
    const text = msgs.map(m => "[" + m.role + "]\\n" + m.content).join("\\n\\n" + "─".repeat(40) + "\\n\\n");
    fileBody.className = "file prompt";
    fileBody.innerHTML = esc(text).replace(/FAILED LAST TIME/g, "<mark>FAILED LAST TIME</mark>");
  }

  function renderSide() {
    if (side === "files") renderFiles(); else { filesBox.innerHTML = ""; renderPrompt(); }
  }

  function renderTerm() {
    const s = current().steps[stepIndex];
    const prevSteps = current().steps.slice(0, stepIndex);
    const head = prevSteps.flatMap(x => x.lines);
    let html = head.map(renderLine).join("\\n");
    if (s.lines.length) html += (html ? "\\n" : "") + s.lines.map(renderLine).join("\\n");
    if (s.status === "refused") html += '\\n<span class="bad">— refused. the task stays queued; the verdict is on disk.</span>';
    if (s.status === "passed") html += '\\n<span class="ok">— passed. the task left the queue.</span>';
    if (s.status === "blocked") html += '\\n<span class="bad">— the ceiling. the project is blocked until you look.</span>';
    if (!s.lines.length) html = '<span class="ts">the queue is loaded; nothing has run yet.</span>' + (html ? "\\n" + html : "");
    term.innerHTML = html;
    term.scrollTop = term.scrollHeight;
  }

  function renderFoot() {
    const s = stepNow(), c = current();
    $("f-root").textContent = c.root;
    $("f-task").textContent = stepIndex === 0 ? "queued" : (s.status === "passed" || s.status === "blocked" ? "settled" : "retrying");
    $("f-verdict").textContent = s.status === "idle" ? "—" : s.status;
    $("f-attempt").textContent = stepIndex + "/" + (c.steps.length - 1);
  }

  function render() {
    paintTabs(); renderTerm(); renderSide(); renderFoot();
    $("status").textContent = stepIndex === 0
      ? "ready — " + current().blurb
      : current().steps[stepIndex].label + " — " + current().steps[stepIndex].status;
    $("step").disabled = stepIndex >= current().steps.length - 1;
    $("play").disabled = playing;
  }

  function advance() {
    if (stepIndex >= current().steps.length - 1) { playing = false; clearInterval(timer); render(); return false; }
    stepIndex++;
    picked = null;
    render();
    return true;
  }

  function play() {
    if (playing) return;
    if (stepIndex >= current().steps.length - 1) stepIndex = 0;
    playing = true;
    render();
    timer = setInterval(() => {
      if (!advance()) { playing = false; render(); }
    }, 1400);
  }

  tabs.addEventListener("click", e => {
    const b = e.target.closest("button[data-i]"); if (!b) return;
    chapter = +b.dataset.i; stepIndex = 0; picked = null; playing = false; clearInterval(timer);
    render();
  });
  sideTabs.addEventListener("click", e => {
    const b = e.target.closest("button[data-side]"); if (!b) return;
    side = b.dataset.side; picked = null; render();
  });
  filesBox.addEventListener("click", e => {
    const b = e.target.closest("button[data-f]"); if (!b) return;
    picked = b.dataset.f; renderFiles();
  });
  $("step").addEventListener("click", () => { playing = false; clearInterval(timer); advance(); });
  $("play").addEventListener("click", play);
  $("reset").addEventListener("click", () => { playing = false; clearInterval(timer); stepIndex = 0; picked = null; render(); });

  render();
})();
</script>
</body>
</html>
"""


def build() -> str:
    data = json.loads(CAPTURE.read_text(encoding="utf-8"))
    blob = json.dumps(data, ensure_ascii=False, separators=(",", ":"))
    # A "</script>" inside a string would end the block early; the engine's own text
    # never contains one, but the page must not be able to break on it.
    blob = blob.replace("</", "<\\/")
    return PAGE_TMPL.replace("%%DATA%%", blob)


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--check", action="store_true",
                    help="fail if docs/index.html is not what the capture renders to")
    args = ap.parse_args()

    html = build()
    if args.check:
        on_disk = PAGE.read_text(encoding="utf-8") if PAGE.is_file() else ""
        if on_disk != html:
            print("STALE: docs/index.html does not match demo/capture.json — "
                  "run tools/build_demo.py", file=sys.stderr)
            return 1
        print(f"demo page matches the capture ({len(html)} chars)")
        return 0

    PAGE.parent.mkdir(parents=True, exist_ok=True)
    PAGE.write_text(html, encoding="utf-8", newline="\n")
    chapters = json.loads(CAPTURE.read_text(encoding="utf-8"))["chapters"]
    steps = sum(len(c["steps"]) - 1 for c in chapters)
    print(f"built {PAGE.relative_to(REPO)} — {len(chapters)} projects, {steps} tasks, {len(html)} chars")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
