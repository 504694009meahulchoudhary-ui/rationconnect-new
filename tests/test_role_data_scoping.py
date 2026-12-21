from contextlib import contextmanager
import uuid

import server


class Rows:
    def __init__(self, values):
        self.values = values

    def __iter__(self):
        return iter(self.values)


class SnapshotConnection:
    def __init__(self, beneficiary_id):
        self.beneficiary_id = beneficiary_id
        self.queries = []
        self.grievance = {
            "id": "RCG-ABC123",
            "category": "Partial quantity",
            "description": "A sample concern",
            "shop": "Sample shop",
            "status": "SUBMITTED",
            "created": "2026-01-01",
            "resolution": "",
        }
        self.transaction = {
            "id": "TX-ABC123",
            "commodity": "Rice",
            "quantity": 2.0,
            "beneficiary": "Sample household",
            "created": "2026-01-01",
        }

    def execute(self, query, params=()):
        self.queries.append((query, params))
        if "FROM inventory" in query:
            return Rows([{"commodity": "Rice", "opening": 240, "received": 0, "distributed": 0}])
        if "FROM warehouse_inventory" in query:
            return Rows([{"commodity": "Rice", "quantity": 1000}])
        if "FROM consignments" in query:
            return Rows([{"stage": "IN_TRANSIT", "updated": "2026-01-01"}])
        if "FROM grievances" in query:
            if "WHERE user_id=?" in query and params != (self.beneficiary_id,):
                return Rows([])
            return Rows([self.grievance])
        if "FROM transactions" in query:
            if "WHERE beneficiary_user_id=?" in query and params != (self.beneficiary_id,):
                return Rows([])
            return Rows([self.transaction])
        if "FROM events" in query:
            return Rows([{"id": 1, "stage": "IN_TRANSIT"}])
        raise AssertionError(f"Unexpected snapshot query: {query}")


def test_beneficiary_snapshot_filters_grievances_and_receipts_by_account(monkeypatch):
    beneficiary_id = uuid.uuid4()
    connection = SnapshotConnection(beneficiary_id)

    @contextmanager
    def fake_connect():
        yield connection

    monkeypatch.setattr(server, "connect", fake_connect)

    own = server.snapshot("beneficiary", beneficiary_id)
    other = server.snapshot("beneficiary", uuid.uuid4())

    assert [item["id"] for item in own["grievances"]] == ["RCG-ABC123"]
    assert [item["id"] for item in own["transactions"]] == ["TX-ABC123"]
    assert own["events"] == []
    assert other["grievances"] == []
    assert other["transactions"] == []
    assert any("WHERE user_id=?" in query for query, _ in connection.queries)
    assert any("WHERE beneficiary_user_id=?" in query for query, _ in connection.queries)


def test_staff_views_only_include_data_for_their_role(monkeypatch):
    connection = SnapshotConnection(uuid.uuid4())

    @contextmanager
    def fake_connect():
        yield connection

    monkeypatch.setattr(server, "connect", fake_connect)

    dealer = server.snapshot("dealer")
    grievance_officer = server.snapshot("grievance")
    admin = server.snapshot("admin")

    assert dealer["grievances"] == []
    assert dealer["transactions"]
    assert grievance_officer["grievances"]
    assert grievance_officer["transactions"] == []
    assert admin["grievances"]
    assert admin["transactions"]
