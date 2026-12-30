import numpy as np
import pytest

from himsat.config import Settings
from himsat.geo.grid import Grid
from himsat.ingest import dem as D

GRID = Grid(epsg=32645, x0=0.0, y0=100.0, res=10.0, width=5, height=4)


def test_terrain_is_read_from_disk_when_the_catalogue_is_down(monkeypatch, tmp_path):
    monkeypatch.setattr(D, "get_settings", lambda: Settings(data_dir=tmp_path))
    want = np.arange(20, dtype="float32").reshape(4, 5)
    monkeypatch.setattr(D, "_fetch_dem", lambda g, c=None: want)
    np.testing.assert_array_equal(D.load_dem(GRID), want)

    def down(g, c=None):
        raise ConnectionError("catalogue down")

    monkeypatch.setattr(D, "_fetch_dem", down)
    np.testing.assert_array_equal(D.load_dem(GRID), want)
    next((tmp_path / "cache" / "dem").glob("*.npy")).write_bytes(b"broken")
    with pytest.raises(ConnectionError):
        D.load_dem(GRID)


def test_mirror_tile_names():
    a = D.mirror_tiles((85.9, 27.9, 86.1, 28.1))
    assert len(a) == 4
    assert a[0].endswith("Copernicus_DSM_COG_10_N27_00_E085_00_DEM/Copernicus_DSM_COG_10_N27_00_E085_00_DEM.tif")
    assert "_S01_00_W071_00_" in D.mirror_tiles((-70.5, -0.6, -70.4, -0.5))[0]
