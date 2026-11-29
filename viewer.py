"""Local report viewer: python viewer.py [port]  ->  http://127.0.0.1:<port>

Index page: one row per real run (ticker, stamp, verdict, judge levels, stage statuses),
journal totals on top, links to the report, data pack and TradingView Pine file.
Reports render as markdown via marked.js (CDN) with a <pre> fallback offline.
skipped: no markdown dependency; add a bundled renderer when offline rendering matters.
"""
import json
import re
import sys
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from urllib.parse import unquote, urlparse

ROOT = Path(__file__).resolve().parent
REPORTS = ROOT / "reports"

STAGE_RE = re.compile(r"^### (.+?) · (.+?) · (.+?)$", re.M)
VERDICT_RE = re.compile(r"^## Final verdict: \*\*(.+?)\*\*", re.M)
JUDGE_RE = re.compile(r"^Judge \((.+?), (.+?)\): \*\*(.+?)\*\*, (.+?) · entry (.+?) · stop (.+?) · Target 1 (.+?) · Target 2 (.+?)$", re.M)


def parse_report(p: Path):
    t = p.read_text(encoding="utf-8", errors="ignore")
    m = JUDGE_RE.search(t)
    judge = m.groups() if m else None
    stages = [(a, c.strip()) for a, _, c in STAGE_RE.findall(t)]
    return {
        "file": p.name,
        "ticker": p.name.split("-")[0],
        "stamp": p.stem.split("-", 1)[1] if "-" in p.stem else "",
        "verdict": (VERDICT_RE.search(t) or [None, "?"])[1],
        "judge": judge,
        "stages": stages,
    }


def esc(s):
    return (s or "").replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


def badge(status):
    cls = "ok" if status.startswith("ok") else ("no" if any(w in status.lower() for w in ("fail", "err", "429", "time")) else "warn")
    return f'<span class="b {cls}">{esc(status)}</span>'


def index_html():
    runs = sorted((parse_report(p) for p in REPORTS.glob("*.md")
                   if "-dryrun" not in p.stem and "scan-" not in p.stem and "datapack" not in p.stem),
                  key=lambda r: r["stamp"], reverse=True)
    rows = []
    for r in runs:
        stage_cells = "".join(f'<div>{esc(a)} {badge(s)}</div>' for a, s in r["stages"])
        j = r["judge"]
        levels = f'entry {esc(j[4])} · stop {esc(j[5])} · T1 {esc(j[6])} · T2 {esc(j[7])}' if j else "—"
        verdict_cls = "go" if r["verdict"].startswith("GO") else "nogo"
        tick, stamp, fname = esc(r["ticker"]), esc(r["stamp"]), esc(r["file"])
        links = f'<a href="/f/{fname}">report</a> · <a href="/f/{tick}-{stamp}-datapack.md">pack</a> · <a href="/f/{tick}-{stamp}.pine">pine</a>'
        rows.append(f"<tr><td>{tick}</td><td>{stamp}</td>"
                    f'<td class="v {verdict_cls}">{esc(r["verdict"])}</td>'
                    f"<td>{esc(levels)}</td><td class='st'>{stage_cells}</td><td>{links}</td></tr>")
    journal = ""
    jf = REPORTS / "journal.csv"
    if jf.exists():
        lines = jf.read_text(encoding="utf-8").strip().splitlines()
        journal = f"<p>Journal: {len(lines) - 1} resolved calls · <code>score</code> prints hit rate, Brier, calibration.</p>"
    return f"""<!doctype html><html><head><meta charset="utf-8"><title>gemini-tradingagents reports</title>
<style>body{{font:14px/1.5 system-ui;margin:24px;background:#111;color:#ddd}}table{{border-collapse:collapse;width:100%}}
td,th{{border:1px solid #333;padding:6px 10px;text-align:left;vertical-align:top}}
th{{background:#1c1c1c}}a{{color:#7ab8ff}}.b{{padding:1px 7px;border-radius:8px;font-size:12px}}
.ok{{background:#1d3a1d;color:#8f8}}.no{{background:#3a1d1d;color:#f88}}.warn{{background:#3a331d;color:#fc6}}
.v.go{{color:#8f8;font-weight:700}}.v.nogo{{color:#f88;font-weight:700}}code{{color:#aaa}}</style></head><body>
<h1>gemini-tradingagents · {esc(str(REPORTS.resolve()))}</h1>{journal}
<table><tr><th>Ticker</th><th>Run (UTC)</th><th>Verdict</th><th>Judge levels</th><th>Stages</th><th>Files</th></tr>
{''.join(rows) or '<tr><td colspan=6>no reports yet</td></tr>'}</table>
<p>Pine files: TradingView → Pine Editor → paste → Add to chart. Research and paper trading only, not financial advice.</p></body></html>"""


PAGE = """<!doctype html><html><head><meta charset="utf-8"><title>{name}</title>
<style>body{{font:14px/1.6 system-ui;margin:40px auto;max-width:900px;background:#111;color:#ddd}}
a{{color:#7ab8ff}}pre{{white-space:pre-wrap;word-break:break-word}}table{{border-collapse:collapse}}td,th{{border:1px solid #333;padding:4px 8px}}</style>
<script src="https://cdn.jsdelivr.net/npm/marked/marked.min.js"></script></head>
<body><p><a href="/">← index</a></p><div id="c">loading…</div>
<script>fetch(window.location.href+'?VIEW=1').then(r=>r.text()).then(t=>{{
  try{{document.getElementById('c').innerHTML=marked.parse(t);}}
  catch(e){{document.getElementById('c').innerHTML='<pre>'+t.replace(/</g,'&lt;')+'</pre>';}}}});</script></body></html>"""


class H(BaseHTTPRequestHandler):
    def _send(self, code, body, ctype="text/html; charset=utf-8"):
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        path = unquote(urlparse(self.path).path)
        if path == "/":
            return self._send(200, index_html().encode("utf-8"))
        if path.startswith("/f/"):
            name = path[3:]
            p = (REPORTS / name).resolve()
            if not str(p).startswith(str(REPORTS.resolve())) or not p.is_file():
                return self._send(404, b"not found")
            if name.endswith((".md", ".pine", ".csv", ".json")) and "VIEW" not in self.path:
                return self._send(200, PAGE.format(name=name).encode("utf-8"))
            ctype = "text/plain; charset=utf-8"
            return self._send(200, p.read_bytes(), ctype)
        return self._send(404, b"not found")

    def log_message(self, *a):
        pass


if __name__ == "__main__":
    port = int(sys.argv[1]) if len(sys.argv) > 1 else 8077
    print(f"viewer on http://127.0.0.1:{port}  (reports: {REPORTS.resolve()})")
    HTTPServer(("127.0.0.1", port), H).serve_forever()
