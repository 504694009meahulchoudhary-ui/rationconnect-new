import server
from pathlib import Path


class Cursor:
    def __init__(self, rows=()):
        self.rows = rows

    def fetchall(self):
        return self.rows

    def fetchone(self):
        return self.rows[0] if self.rows else None


class MigrationConnection:
    def __init__(self):
        self.applied = {}
        self.statements = []

    def execute(self, sql, params=()):
        self.statements.append((sql, params))
        if "SELECT version FROM schema_migrations" in sql:
            return Cursor([{"version": version} for version in self.applied])
        if "INSERT INTO schema_migrations" in sql:
            version, name = params
            self.applied[version] = name
        return Cursor()

    def executescript(self, sql):
        self.statements.append((sql, ()))


class StatementRecorder:
    def __init__(self):
        self.statements = []

    def execute(self, statement):
        self.statements.append(statement)


def test_migrations_are_ordered_and_recorded_once(tmp_path, monkeypatch):
    migration_dir = tmp_path / "migrations"
    migration_dir.mkdir()
    (migration_dir / "002_add_index.sql").write_text("CREATE INDEX test_index;", encoding="utf-8")
    (migration_dir / "001_initial.sql").write_text("CREATE TABLE test_table;", encoding="utf-8")
    monkeypatch.setattr(server, "ROOT", tmp_path)
    connection = MigrationConnection()

    server.apply_migrations(connection)
    first_run_count = len(connection.statements)
    server.apply_migrations(connection)

    assert connection.applied == {
        1: "001_initial.sql",
        2: "002_add_index.sql",
    }
    assert [statement for statement, _ in connection.statements if statement.startswith("CREATE ")] == [
        "CREATE TABLE test_table;",
        "CREATE INDEX test_index;",
    ]
    assert len(connection.statements) == first_run_count + 3
    assert connection.statements[0][0].startswith("SELECT pg_advisory_xact_lock")


def test_demo_account_migration_does_not_split_inside_comment():
    migration = Path(server.ROOT, "migrations", "003_demo_accounts.sql").read_text(encoding="utf-8")
    recorder = StatementRecorder()

    server.PGConnection(recorder).executescript(migration)

    assert any(statement.lstrip().startswith("INSERT INTO users") for statement in recorder.statements)
    assert not any(statement.lstrip().startswith("no plaintext") for statement in recorder.statements)
