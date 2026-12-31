"""Run project scripts in a private Kaggle notebook (4 processors, 30 GB memory, fast network) and fetch the results.

The package source and the small input files travel inside the script; nothing has to be public. The token is read from
the environment (KAGGLE_API_TOKEN) by the Kaggle client and is never written anywhere.

    python research/kaggle_run.py push NAME --user USER --file data/research/lhende/meta.json=lhende/meta.json \
        --run "research/slip_sums.py --name lhende ... --cache-only" --run "research/exp_position_states.py lhende 2022-01-01 2026-01-01"
    python research/kaggle_run.py status NAME --user USER
    python research/kaggle_run.py fetch NAME --user USER --to data/research/kaggle
"""

from __future__ import annotations

import argparse
import base64
import io
import json
import re
import subprocess
import tempfile
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
CLIENT = ["uvx", "kaggle"]
RUN = '''import base64, io, os, shlex, shutil, subprocess, sys, time, zipfile
zipfile.ZipFile(io.BytesIO(base64.b64decode("{blob}"))).extractall("/tmp/src")
subprocess.check_call([sys.executable, "-m", "pip", "install", "-q", {packages}])
env = {{**os.environ, "PYTHONPATH": "/tmp/src:/tmp/src/research", "PYTHONUNBUFFERED": "1", "HIMSAT_RESEARCH_DIR": "/tmp/work",
       "HIMSAT_LLM_BACKEND": "none", **{env!r}}}
for cmd in {commands!r}:
    t = time.time()
    print("==", cmd, flush=True)
    subprocess.check_call([sys.executable, *shlex.split(cmd)], cwd="/tmp/src", env=env)
    print(f"== done in {{time.time() - t:.0f}} s", flush=True)
for f in {outputs!r}:
    dst = os.path.join("/kaggle/working", os.path.basename(f.rstrip("/")) if "=" not in f else f.split("=")[1])
    src = f.split("=")[0]
    shutil.copytree(src, dst) if os.path.isdir(src) else shutil.copy(src, dst)
'''
PACKAGES = ["rasterio", "pystac-client", "planetary-computer", "pydantic-settings", "pyproj", "shapely", "sqlalchemy", "alembic",
            "httpx", "typer", "rich", "scikit-image"]


def push(a: argparse.Namespace) -> None:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        for f in [*ROOT.glob("himsat/**/*.py"), *ROOT.glob("config/*.yaml"), *ROOT.glob("research/*.py"), *ROOT.glob("scripts/*.py"),
                  ROOT / "research/PROTOCOL.md", ROOT / "research/results/slices.json"]:
            z.write(f, f.relative_to(ROOT).as_posix())
        for pair in a.file:  # local=target; targets are relative to the work folder
            src, dst = pair.split("=")
            z.write(src, f"_work/{dst}")
    commands = ["-c \"import shutil, os; os.path.isdir('_work') and shutil.copytree('_work', '/tmp/work', dirs_exist_ok=True)\"", *a.run]
    code = RUN.format(blob=base64.b64encode(buf.getvalue()).decode(), packages=", ".join(map(repr, PACKAGES)), commands=commands,
                      outputs=a.output, env=dict(e.split("=", 1) for e in a.env))
    with tempfile.TemporaryDirectory() as d:
        Path(d, "run.py").write_text(code, encoding="utf-8")
        Path(d, "kernel-metadata.json").write_text(json.dumps({
            "id": f"{a.user}/{a.name}", "title": a.name, "code_file": "run.py", "language": "python", "kernel_type": "script",
            "is_private": True, "enable_gpu": False, "enable_internet": True}))
        print(f"{len(code) / 1e6:.1f} MB")
        subprocess.check_call([*CLIENT, "kernels", "push", "-p", d])


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("what", choices=["push", "status", "fetch"])
    ap.add_argument("name")
    ap.add_argument("--user", required=True)
    ap.add_argument("--file", action="append", default=[])
    ap.add_argument("--run", action="append", default=[])
    ap.add_argument("--output", action="append", default=[])
    ap.add_argument("--env", action="append", default=[])
    ap.add_argument("--to", default="data/research/kaggle")
    a = ap.parse_args()
    if not re.fullmatch(r"[a-z0-9-]+", a.name):
        raise SystemExit("the name may contain a-z, 0-9 and -")
    if a.what == "push":
        for text in [*a.run, *a.output, *a.env]:  # Git Bash on Windows turns /tmp/... into C:/...: use MSYS_NO_PATHCONV=1
            if re.search(r"(^|[=\s])[A-Za-z]:[/\\]", text):
                raise SystemExit(f"this is a Windows path, not one on Kaggle: {text}")
        push(a)
    elif a.what == "status":
        subprocess.check_call([*CLIENT, "kernels", "status", f"{a.user}/{a.name}"])
    else:
        Path(a.to, a.name).mkdir(parents=True, exist_ok=True)
        subprocess.check_call([*CLIENT, "kernels", "output", f"{a.user}/{a.name}", "-p", str(Path(a.to, a.name))])


if __name__ == "__main__":
    main()
