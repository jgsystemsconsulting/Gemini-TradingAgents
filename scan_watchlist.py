"""Tiered watchlist scanner: run the desk across many tickers, one summary table.

Usage:
  python scan_watchlist.py [--file watchlist.txt] [--fast] [--parallel 5] [--limit N] [--extra "..."]
Defaults: --fast (cheap screen), parallel 5, file watchlist.txt (one ticker per line, # comments).

Each ticker runs the normal CLI in a subprocess (its own report lands in reports/ as usual);
at the end a reports/scan-<stamp>.md table lists verdicts so candidates for a full --deep
committee run are easy to pick. Journal + calibration keep working per ticker.
"""
import argparse
import subprocess
import sys
import concurrent.futures as cf
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent
PY = ROOT / ".venv" / "Scripts" / "python.exe"


def run_one(sym, extra):
    cmd = [str(PY), "-m", "gemini_tradingagents", sym] + extra
    p = subprocess.run(cmd, cwd=ROOT, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=7200)
    verdict, line = "?", ""
    import re
    for f in sorted((ROOT / "reports").glob(f"{sym}-*.md")):
        if "-dryrun" in f.stem or "datapack" in f.stem:
            continue
        t = f.read_text(encoding="utf-8", errors="ignore")
        m = re.search(r"^## Final verdict: \*\*(.+?)\*\*", t, re.M)
        if m:
            verdict, line = m.group(1), f.name
    return sym, verdict, line, ("ok" if p.returncode == 0 else f"exit {p.returncode}: {p.stderr.strip()[-200:]}")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--file", default="watchlist.txt")
    ap.add_argument("--parallel", type=int, default=5)
    ap.add_argument("--limit", type=int, default=0, help="first N tickers only (testing)")
    ap.add_argument("--full", action="store_true", help="full run (default is --fast screen)")
    ap.add_argument("--extra", default="", help="extra CLI args, quoted, e.g. --deep")
    a = ap.parse_args()
    syms = []
    for raw in (ROOT / a.file).read_text(encoding="utf-8").splitlines():
        raw = raw.strip()
        if raw and not raw.startswith("#"):
            syms.extend(raw.split())
    if a.limit:
        syms = syms[:a.limit]
    extra = ([] if a.full else ["--fast"]) + (a.extra.split() if a.extra else [])
    print(f"scanning {len(syms)} tickers ({'full' if a.full else 'fast'}), parallel {a.parallel}: {', '.join(syms)}")
    out = []
    with cf.ThreadPoolExecutor(max_workers=a.parallel) as ex:
        for sym, verdict, line, err in ex.map(lambda s: run_one(s, extra), syms):
            print(f"  {sym:6s} {verdict:12s} {err}")
            out.append((sym, verdict, line))
    stamp = datetime.now(timezone.utc).strftime("%Y%m%d-%H%M")
    rows = "\n".join(f"| {s} | **{v}** | {line} |" for s, v, line in out)
    (ROOT / "reports" / f"scan-{stamp}.md").write_text(
        f"# Watchlist scan {stamp} ({'full' if a.full else 'fast'})\n\n"
        f"| Ticker | Verdict | Report |\n|---|---|---|\n{rows}\n\n"
        "Full-run candidates: GO / GO SMALLER rows, or NO-GO rows whose report shows a near-miss "
        "(one rule failing on thin data). Then: python -m gemini_tradingagents <SYM> --extra --deep\n", encoding="utf-8")
    print(f"summary: reports/scan-{stamp}.md")


if __name__ == "__main__":
    sys.exit(main())
