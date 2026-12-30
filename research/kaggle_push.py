"""Run ``slip_sums.py`` for one area as a private Kaggle CPU notebook (fast network, 30 GB RAM).

The package source travels inside the script, so nothing has to be public.

    python research/kaggle_push.py lhende 85.30 28.12 85.72 28.42 --user <kaggle user>
"""

from __future__ import annotations

import argparse
import base64
import io
import json
import subprocess
import tempfile
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
RUN = '''import base64, io, subprocess, sys, zipfile
zipfile.ZipFile(io.BytesIO(base64.b64decode("{blob}"))).extractall("/tmp/src")
subprocess.check_call([sys.executable, "-m", "pip", "install", "-q", "rasterio", "pystac-client",
                       "planetary-computer", "pydantic-settings", "pyproj", "shapely"])
subprocess.check_call([sys.executable, "research/slip_sums.py", *{args!r}], cwd="/tmp/src",
                      env={{**__import__("os").environ, "PYTHONPATH": "/tmp/src"}})
'''


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("name")
    ap.add_argument("bbox", nargs=4)
    ap.add_argument("--user", required=True)
    ap.add_argument("--start", default="2017")
    ap.add_argument("--end", default="2026")
    ap.add_argument("--max-scenes", default="0")
    a = ap.parse_args()
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        for f in [*ROOT.glob("himsat/**/*.py"), *ROOT.glob("config/*.yaml"), ROOT / "research/slip_sums.py"]:
            z.write(f, f.relative_to(ROOT).as_posix())
    args = ["--name", a.name, "--bbox", *a.bbox, "--start", a.start, "--end", a.end, "--max-scenes", a.max_scenes,
            "--out", "/kaggle/working"]
    slug = f"slip-sums-{a.name}"
    with tempfile.TemporaryDirectory() as d:
        Path(d, "run.py").write_text(RUN.format(blob=base64.b64encode(buf.getvalue()).decode(), args=args))
        Path(d, "kernel-metadata.json").write_text(json.dumps({
            "id": f"{a.user}/{slug}", "title": slug, "code_file": "run.py", "language": "python",
            "kernel_type": "script", "is_private": True, "enable_gpu": False, "enable_internet": True}))
        subprocess.check_call(["kaggle", "kernels", "push", "-p", d])


if __name__ == "__main__":
    main()
