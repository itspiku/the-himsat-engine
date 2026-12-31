import http.server
import re
import threading

import numpy as np
import rasterio

from himsat.config import Settings
from himsat.geo.grid import Grid
from himsat.ingest import loader as L

GRID = Grid(epsg=32645, x0=0.0, y0=640.0, res=10.0, width=64, height=64)


def test_a_damaged_cached_image_is_fetched_again(monkeypatch, tmp_path):
    monkeypatch.setattr(L, "get_settings", lambda: Settings(data_dir=tmp_path))
    want = np.random.default_rng(0).random((64, 64), dtype="float32")
    src = tmp_path / "source.tif"
    with rasterio.open(src, "w", driver="GTiff", width=64, height=64, count=1, dtype="float32", crs="EPSG:32645",
                       transform=GRID.transform) as dst:
        dst.write(want, 1)
    np.testing.assert_allclose(L.read_to_grid(str(src), GRID, cache=True), want)
    cached = next((tmp_path / "cache" / "rasters").rglob("*.tif"))
    data = cached.read_bytes()
    cached.write_bytes(data[:len(data) // 2])  # the header still reads, the image does not
    np.testing.assert_allclose(L.read_to_grid(str(src), GRID, cache=True), want)
    src.unlink()  # the repaired copy is used from now on
    np.testing.assert_allclose(L.read_to_grid(str(src), GRID, cache=True), want)
    assert not list((tmp_path / "cache").rglob("*.tmp.tif"))


def test_a_cut_off_download_is_read_again(monkeypatch, tmp_path):
    """GDAL remembers a cut-off reply by address: retrying the same address fails for as long as the process runs."""
    size = 2048
    want = np.random.default_rng(0).random((size, size), dtype="float32")
    grid = Grid(epsg=32645, x0=0.0, y0=size * 10.0, res=10.0, width=size, height=size)
    path = tmp_path / "source.tif"
    with rasterio.open(path, "w", driver="GTiff", width=size, height=size, count=1, dtype="float32", crs="EPSG:32645",
                       transform=grid.transform, tiled=True, blockxsize=512, blockysize=512,
                       compress="deflate") as dst:
        dst.write(want, 1)
    data = path.read_bytes()
    cut_short = []
    faulty = threading.Event()
    faulty.set()

    class Server(http.server.BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"

        def log_message(self, *args):
            pass

        def _head(self, status, length):
            self.send_response(status)
            self.send_header("Accept-Ranges", "bytes")
            self.send_header("Content-Length", str(length))

        def do_HEAD(self):
            self._head(200, len(data))
            self.end_headers()

        def do_GET(self):
            a, b = re.match(r"bytes=(\d+)-(\d+)", self.headers["Range"]).groups()
            a, b = int(a), min(int(b), len(data) - 1)
            body = data[a:b + 1]
            if a > 0 and faulty.is_set():  # everything but the header arrives incomplete
                cut_short.append(a)
                body = body[:len(body) // 10]
            self._head(206, len(body))
            self.send_header("Content-Range", f"bytes {a}-{b}/{len(data)}")
            self.end_headers()
            self.wfile.write(body)

    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Server)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    monkeypatch.setattr("himsat.util.time.sleep", lambda s: faulty.clear())  # well again before the retry
    try:
        got = L.read_to_grid(f"http://127.0.0.1:{server.server_port}/source.tif", grid, cache=False)
    finally:
        server.shutdown()
        server.server_close()
    assert cut_short
    np.testing.assert_allclose(got, want)
