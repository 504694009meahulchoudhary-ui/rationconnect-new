import server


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
