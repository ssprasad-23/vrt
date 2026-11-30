"""Moderate every image in a folder locally (no AWS needed) and print the results.

    python -m scripts.check_images                    # uses ./test_images
    python -m scripts.check_images path/to/folder --all   # --all also shows non-flagged detections
    python -m scripts.check_images --json                 # machine-readable output
    python -m scripts.check_images --no-html              # skip the HTML gallery

By default it also writes results/index.html (images + boxes + verdicts) and prints a clickable link to it.\nAdd --open to open it in the browser automatically.

Every run also copies each image into pass/ or failed/ (originals are not moved).
Add --no-sort to skip that.

Uses the same detector + policy as the worker, so verdicts match production.
"""
from __future__ import annotations

import argparse
import filecmp
import json
import shutil
import sys
import time
import socket
import subprocess
import webbrowser
from pathlib import Path

from src.config.settings import settings
from src.services import policy
from src.services.policy import VideoAggregate
from src.utility.detector import Detector, decode_image

EXTS = {".jpg", ".jpeg", ".png", ".webp"}
COLORS = {policy.PASS: "\033[32m", policy.FAIL: "\033[31m"}
RESET = "\033[0m"
SORT_DIRS = {policy.PASS: Path("pass"), policy.FAIL: Path("failed")}


GALLERY = """<!doctype html><meta charset=utf-8><title>Moderation results</title>
<style>
body{font:14px system-ui;margin:0;background:#111;color:#eee}
header{position:sticky;top:0;background:#1b1b1b;padding:10px 16px;display:flex;gap:14px;align-items:center;z-index:5;flex-wrap:wrap}
button{background:#333;color:#eee;border:0;padding:6px 12px;border-radius:6px;cursor:pointer}button.on{background:#4b7bec}
#grid{display:grid;grid-template-columns:repeat(auto-fill,minmax(260px,1fr));gap:12px;padding:16px}
.card{background:#1b1b1b;border-radius:8px;overflow:hidden}.card.fail{outline:2px solid #e74c3c}.card.pass{outline:2px solid #2ecc71}
.wrap{position:relative;line-height:0}.wrap img{width:100%;display:block}
.box{position:absolute;border:2px solid #e74c3c;box-sizing:border-box}.exp{color:#e74c3c;font-weight:600;margin-top:4px}
.meta{padding:8px 10px}.badge{font-weight:700;padding:1px 8px;border-radius:4px;margin-right:6px}
.pass .badge{background:#2ecc71;color:#000}.fail .badge{background:#e74c3c}.sm{color:#aaa;font-size:12px}
</style>
<header><b>Moderation results</b><span id=counts></span>
<button data-f=all class=on>All</button><button data-f=fail>Fail</button><button data-f=pass>Pass</button>
<button id=sort>Sort: score high&rarr;low</button></header>
<div id=grid></div>
<script>
const rows=__DATA__;let filter="all",desc=true;
const esc=s=>s.replace(/[&<>"]/g,c=>({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;"}[c]));
function draw(){
 const list=rows.filter(r=>filter=="all"||r.verdict==filter).sort((a,b)=>desc?b.max_score-a.max_score:a.max_score-b.max_score);
 document.getElementById("counts").textContent=list.length+" of "+rows.length+" shown";
 document.getElementById("grid").innerHTML=list.map(r=>{
  const [w,h]=r.size;
  const boxes=r.flagged.filter(d=>h&&w).map(d=>{const [x,y,bw,bh]=d.box;
   return `<div class="box" style="left:${x/w*100}%;top:${y/h*100}%;width:${bw/w*100}%;height:${bh/h*100}%"></div>`}).join("");
  const what=[...new Set(r.flagged.map(d=>d.label.replace(/_/g," ").toLowerCase()))].join(", ");
  return `<div class="card ${r.verdict}"><div class=wrap><img loading=lazy src="${r.uri}">${boxes}</div>
  <div class=meta><span class=badge>${r.verdict.toUpperCase()}</span>score ${r.max_score.toFixed(3)}<div class=sm>${esc(r.file)}</div>${what?`<div class=exp>${esc(what)}</div>`:""}</div></div>`}).join("");
}
document.querySelectorAll("button[data-f]").forEach(b=>b.onclick=()=>{filter=b.dataset.f;document.querySelectorAll("button[data-f]").forEach(x=>x.classList.toggle("on",x==b));draw()});
document.getElementById("sort").onclick=e=>{desc=!desc;e.target.innerHTML="Sort: score "+(desc?"high&rarr;low":"low&rarr;high");draw()};
draw();
</script>"""


def write_gallery(rows: list[dict], out_dir: Path) -> Path:
    """Self-contained HTML page; images are referenced from where they are (not copied)."""
    out_dir.mkdir(exist_ok=True)
    data = json.dumps(rows).replace("</", "<\\/")
    page = out_dir / "index.html"
    page.write_text(GALLERY.replace("__DATA__", data))
    return page


def sort_images(rows: list[dict], folder: Path) -> None:
    """Copy each image into the folder for its verdict, removing an outdated copy from the other one."""
    source = folder.resolve()
    if any(source.is_relative_to(d.resolve()) for d in SORT_DIRS.values()):
        print(f"Not sorting: {folder}/ is one of the output folders.", file=sys.stderr)
        return
    for d in SORT_DIRS.values():
        d.mkdir(exist_ok=True)
    for r in rows:
        original = folder / r["file"]
        for verdict, d in SORT_DIRS.items():
            target = d / r["file"]
            if verdict == r["verdict"]:
                target.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(original, target)
            elif target.is_file() and filecmp.cmp(original, target, shallow=False):
                target.unlink()  # verdict changed since an earlier run
    counts = ", ".join(f"{sum(r['verdict'] == v for r in rows)} to {d}/" for v, d in SORT_DIRS.items())
    print(f"Copied {counts}", file=sys.stderr)  # stderr keeps --json output clean


def serve(port: int = 8000) -> None:
    """Start a detached static server on the project root (if not already running) so the page has an http:// link."""
    with socket.socket() as sk:
        if sk.connect_ex(("127.0.0.1", port)) == 0:
            return
    subprocess.Popen([sys.executable, "-m", "http.server", str(port), "--bind", "127.0.0.1"],
                     stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)
    time.sleep(0.5)


def progress(done: int, total: int, start: float, name: str) -> None:
    """One-line progress bar on stderr (so --json output on stdout stays clean)."""
    width = 30
    filled = int(width * done / total)
    elapsed = time.monotonic() - start
    eta = elapsed / done * (total - done) if done else 0
    line = f"\r[{'#' * filled}{'-' * (width - filled)}] {done}/{total} {done / total:4.0%}  ETA {eta:3.0f}s  {name[:30]:<30}"
    sys.stderr.write(line)
    if done == total:
        sys.stderr.write("\n")
    sys.stderr.flush()


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("folder", nargs="?", type=Path, default=Path("test_images"))
    ap.add_argument("--all", action="store_true", help="show every detection, not just policy-relevant ones")
    ap.add_argument("--json", action="store_true", help="print JSON instead of a table")
    ap.add_argument("--no-html", action="store_true", help="don't write/open the HTML gallery")
    ap.add_argument("--open", action="store_true", help="also open the gallery in the browser automatically")
    ap.add_argument("--no-sort", action="store_true", help="don't copy images into pass/ and failed/")
    ap.add_argument("--out", type=Path, default=Path("results"), help="folder for the HTML gallery")
    args = ap.parse_args()

    files = sorted(p for p in args.folder.rglob("*") if p.suffix.lower() in EXTS)
    if not files:
        raise SystemExit(f"No images found in {args.folder}/ - add some .jpg/.png/.webp files")

    detector = Detector(settings.model_path or None, settings.model_resolution)
    policy.validate_labels(detector.labels)

    rows = []
    start = time.monotonic()
    for n, f in enumerate(files, 1):
        progress(n - 1, len(files), start, f.name) if n == 1 else None
        data = f.read_bytes()
        dets = detector.detect_batch([data])[0] or []
        img = decode_image(data)
        h, w = img.shape[:2] if img is not None else (0, 0)
        agg = VideoAggregate()
        agg.add_frame(f.name, dets, None)
        rows.append({
            "file": str(f.relative_to(args.folder)),
            "uri": "/" + f.resolve().relative_to(Path.cwd()).as_posix(),
            "size": [w, h],
            "verdict": agg.verdict,
            "max_score": round(agg.max_score, 4),
            "flagged": agg.detections,
            "all_detections": [{"label": d["class"], "score": round(float(d["score"]), 4),
                                "box": [int(x) for x in d["box"]]} for d in dets],
        })
        progress(n, len(files), start, f.name)

    if not args.no_sort:
        sort_images(rows, args.folder)

    if args.json:
        print(json.dumps([{k: v for k, v in r.items() if k not in ("uri", "size")} for r in rows], indent=2))
        return

    width = max(len(r["file"]) for r in rows)
    print(f"\nPolicy {policy.POLICY_VERSION} - {len(rows)} image(s) from {args.folder}/\n")
    for r in rows:
        c = COLORS[r["verdict"]]
        print(f"{r['file']:<{width}}  {c}{r['verdict'].upper():<5}{RESET}  max_score={r['max_score']:.3f}")
        for d in r["flagged"]:
            print(f"    {d['label']:<26} {d['score']:.3f}  box={d['box']}")
        if args.all:
            for d in sorted(r["all_detections"], key=lambda d: -d["score"]):
                print(f"    . {d['label']:<24} {d['score']:.3f}")
    counts = {v: sum(r["verdict"] == v for r in rows) for v in (policy.PASS, policy.FAIL)}
    print("\nSummary: " + ", ".join(f"{n} {v}" for v, n in counts.items()))

    if not args.no_html:
        page = write_gallery(rows, args.out)
        serve()
        url = "http://localhost:8000/" + page.resolve().relative_to(Path.cwd()).as_posix()
        print(f"\nOpen the results page (Cmd+click):  {url}\n")
        if args.open:
            webbrowser.open(url)


if __name__ == "__main__":
    main()
