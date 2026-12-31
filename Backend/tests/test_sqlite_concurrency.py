import threading

from sqlalchemy import text

from app.db.database import SQLITE_BUSY_TIMEOUT_SECONDS, _create_local_engine


def test_local_sqlite_engine_waits_for_a_short_write_lock(tmp_path):
    database_path = tmp_path / "concurrent-writes.sqlite"
    engine = _create_local_engine(f"sqlite:///{database_path.as_posix()}")
    try:
        with engine.begin() as connection:
            connection.execute(text("CREATE TABLE write_probe (value INTEGER NOT NULL)"))

        blocker = engine.connect()
        blocker.exec_driver_sql("BEGIN IMMEDIATE")
        blocker.execute(text("INSERT INTO write_probe (value) VALUES (1)"))
        release_lock = threading.Timer(0.2, blocker.commit)
        release_lock.start()

        try:
            with engine.begin() as writer:
                writer.execute(text("INSERT INTO write_probe (value) VALUES (2)"))
        finally:
            release_lock.join()
            blocker.close()

        with engine.connect() as connection:
            busy_timeout = connection.exec_driver_sql("PRAGMA busy_timeout").scalar_one()
            journal_mode = connection.exec_driver_sql("PRAGMA journal_mode").scalar_one()
            row_count = connection.execute(
                text("SELECT COUNT(*) FROM write_probe")
            ).scalar_one()

        assert SQLITE_BUSY_TIMEOUT_SECONDS == 30
        assert busy_timeout == SQLITE_BUSY_TIMEOUT_SECONDS * 1000
        assert journal_mode.lower() == "wal"
        assert row_count == 2
    finally:
        engine.dispose()
