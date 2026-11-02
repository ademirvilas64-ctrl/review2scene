"""启动时等数据库：数据库没就绪时重试，到时限才放弃。"""

import psycopg
import pytest

import app.__main__ as entry
import app.db


def test_wait_for_db_retries_until_database_is_ready(monkeypatch):
    calls = []

    class Conn:
        def __enter__(self):
            return self

        def __exit__(self, *exc):
            return False

    def fake_connect():
        calls.append(1)
        if len(calls) < 3:
            raise psycopg.OperationalError('database "r2s" does not exist')
        return Conn()

    monkeypatch.setattr(app.db, "connect", fake_connect)
    monkeypatch.setattr(entry.time, "sleep", lambda s: None)
    entry._wait_for_db(timeout_s=60)
    assert len(calls) == 3


def test_wait_for_db_gives_up_after_timeout(monkeypatch):
    def fake_connect():
        raise psycopg.OperationalError("failed to resolve host 'db'")

    clock = iter(range(0, 1000, 10))
    monkeypatch.setattr(app.db, "connect", fake_connect)
    monkeypatch.setattr(entry.time, "sleep", lambda s: None)
    monkeypatch.setattr(entry.time, "monotonic", lambda: next(clock))
    with pytest.raises(psycopg.OperationalError):
        entry._wait_for_db(timeout_s=30)
