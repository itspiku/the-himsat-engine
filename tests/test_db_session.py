import sqlite3

from sqlalchemy import text

from himsat.db.session import get_engine


def test_connecting_while_another_connection_writes_does_not_fail(tmp_path):
    path = tmp_path / "busy.db"
    other = sqlite3.connect(path, isolation_level=None)
    other.execute("CREATE TABLE t (x INTEGER)")
    other.execute("BEGIN IMMEDIATE")  # holds the file, so the switch to WAL is refused
    engine = get_engine(f"sqlite:///{path.as_posix()}")
    with engine.connect() as c:
        assert c.execute(text("SELECT count(*) FROM t")).scalar() == 0
    other.execute("COMMIT")
    engine.dispose()
    with engine.connect() as c:
        assert c.execute(text("PRAGMA journal_mode")).scalar() == "wal"
    engine.dispose()
    other.close()
