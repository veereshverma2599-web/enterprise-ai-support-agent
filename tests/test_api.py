"""HTTP behaviour: status codes, roles, error format and the full approval flow."""

import pytest
from fastapi.testclient import TestClient
from pydantic import ValidationError

from app.core.container import Container
from app.core.security import Principal, Role
from app.main import create_app
from tests.conftest import ALICE, BOB, ERIN, FRANK, headers, make_settings

ADMIN = Principal("root.admin", Role.ADMIN)
API = "/api/v1"


def test_health(client):
    response = client.get(f"{API}/health")
    assert response.status_code == 200
    assert response.json()["checks"] == {"database": "ok", "vector_store": "ok"}
    assert response.headers["X-Request-ID"]


def test_demo_page(client):
    response = client.get("/")
    assert response.status_code == 200
    assert "Approval queue" in response.text


def test_errors_have_one_format_and_carry_the_request_id(client):
    response = client.get(
        f"{API}/tickets/INC-9999", headers={**headers(ALICE), "X-Request-ID": "abc-1"}
    )
    assert response.status_code == 404
    assert response.json()["error"] == {
        "code": "not_found",
        "message": "Ticket INC-9999 was not found",
        "request_id": "abc-1",
    }
    invalid = client.post(f"{API}/chat", json={"message": ""})
    assert invalid.status_code == 422
    assert invalid.json()["error"]["details"][0]["field"] == "body.message"


def test_unexpected_errors_do_not_leak_details(client, container, monkeypatch):
    def boom(*_, **__):
        raise RuntimeError("secret connection string")

    monkeypatch.setattr(container.tickets, "search", boom)
    response = client.get(f"{API}/tickets")
    assert response.status_code == 500
    assert "secret" not in response.text


def test_ticket_lifecycle(client):
    created = client.post(
        f"{API}/tickets",
        json={"title": "Broken mouse", "description": "Left button", "category": "hardware"},
        headers=headers(ALICE),
    )
    assert created.status_code == 201
    ticket = created.json()
    assert ticket["assigned_team"] == "Workplace IT"
    assert ticket["created_at"].endswith(("Z", "+00:00"))
    url = f"{API}/tickets/{ticket['id']}"

    assert client.get(url, headers=headers(BOB)).status_code == 404
    commented = client.post(f"{url}/comments", json={"body": "Any news?"}, headers=headers(ALICE))
    assert commented.json()["comments"][0]["author"] == "alice.johnson"
    fix = {"status": "resolved", "resolution": "Replaced"}
    assert client.patch(url, json=fix, headers=headers(ALICE)).status_code == 403
    assert client.patch(url, json=fix, headers=headers(ERIN)).json()["status"] == "resolved"
    assert client.patch(url, json={}, headers=headers(ERIN)).status_code == 422
    assert client.delete(url, headers=headers(ERIN)).status_code == 403
    assert client.delete(url, headers=headers(ADMIN)).status_code == 204
    assert client.get(url, headers=headers(ERIN)).status_code == 404


def test_ticket_search_is_scoped_by_role(client):
    mine = client.get(f"{API}/tickets", headers=headers(ALICE)).json()
    assert {t["requester"] for t in mine} == {"alice.johnson"}
    everything = client.get(f"{API}/tickets", headers=headers(ERIN)).json()
    assert len({t["requester"] for t in everything}) > 1
    vpn = client.get(f"{API}/tickets?q=vpn&status=resolved", headers=headers(ERIN)).json()
    assert [t["title"] for t in vpn] == ["VPN error 809 on hotel network"]


def test_upload_search_and_delete_a_document(client):
    file = {"file": ("quokka.md", b"# Quokka\n\n## Care\n\nFeed the quokka at noon.", "text/plain")}
    assert client.post(f"{API}/documents", files=file, headers=headers(ALICE)).status_code == 403
    response = client.post(
        f"{API}/documents", files=file, data={"access": "staff"}, headers=headers(ADMIN)
    )
    assert response.status_code == 201
    document = response.json()["document"]
    assert (document["title"], document["access"]) == ("Quokka", "staff")

    query = {"query": "feed the quokka"}
    staff = client.post(f"{API}/search", json=query, headers=headers(ERIN)).json()["hits"]
    assert staff[0]["section"] == "Care"
    employee = client.post(f"{API}/search", json=query, headers=headers(ALICE)).json()["hits"]
    assert all(h["filename"] != "quokka.md" for h in employee)

    url = f"{API}/documents/{document['id']}"
    assert client.delete(url, headers=headers(ERIN)).status_code == 403
    assert client.delete(url, headers=headers(ADMIN)).status_code == 204
    assert client.delete(url, headers=headers(ADMIN)).status_code == 404


def test_upload_limits(client, container):
    bad_type = {"file": ("a.exe", b"MZ", "application/octet-stream")}
    assert (
        client.post(f"{API}/documents", files=bad_type, headers=headers(ADMIN)).status_code == 422
    )
    container.settings.max_upload_mb = 1
    large = {"file": ("big.txt", b"x" * (1024 * 1024 + 1), "text/plain")}
    assert client.post(f"{API}/documents", files=large, headers=headers(ADMIN)).status_code == 413


def test_ask(client):
    body = client.post(f"{API}/ask", json={"question": "What is the hotel limit?"}).json()
    assert body["grounded"]
    assert body["citations"][0]["page"] == 1


def test_explain_shows_every_stage_and_respects_access(client):
    body = {"question": "How do I restart the VPN gateway?"}
    result = client.post(f"{API}/rag/explain", json=body, headers=headers(ALICE)).json()
    assert [s["name"] for s in result["stages"]] == ["vector", "bm25", "hybrid", "hybrid_rerank"]
    assert all(h["access"] == "all" for s in result["stages"] for h in s["hits"])
    asked = client.post(f"{API}/ask", json=body, headers=headers(ALICE)).json()
    assert result["answer"] == asked


def test_approval_flow_over_http(client):
    chat = client.post(
        f"{API}/chat", json={"message": "Reset my password please"}, headers=headers(ALICE)
    ).json()
    assert chat["status"] == "awaiting_approval"
    approval_id = chat["pending_approval"]["id"]
    url = f"{API}/approvals/{approval_id}"

    assert client.get(url, headers=headers(BOB)).status_code == 404
    assert client.get(f"{API}/approvals", headers=headers(BOB)).json() == []
    queue = client.get(f"{API}/approvals?status=pending", headers=headers(FRANK)).json()
    assert [a["id"] for a in queue] == [approval_id]

    decision = {"approved": True, "note": "ok"}
    assert client.post(f"{url}/decision", json=decision, headers=headers(ALICE)).status_code == 403
    done = client.post(f"{url}/decision", json=decision, headers=headers(FRANK))
    assert done.json()["status"] == "completed"
    assert client.post(f"{url}/decision", json=decision, headers=headers(FRANK)).status_code == 409

    thread = client.get(f"{API}/conversations/{chat['thread_id']}", headers=headers(ALICE)).json()
    assert [m["role"] for m in thread["messages"]] == ["user", "assistant"]


def test_api_key_authentication(tmp_path):
    settings = make_settings(
        tmp_path, auth_enabled=True, api_keys="k-alice:alice.johnson:employee,k-root:root:admin"
    )
    container = Container(settings)
    try:
        with TestClient(create_app(container=container)) as client:
            assert client.get(f"{API}/health").status_code == 200
            assert client.get(f"{API}/tickets").status_code == 401
            assert client.get(f"{API}/tickets", headers={"X-API-Key": "no"}).status_code == 401
            # The development headers must not work together with real authentication.
            spoofed = {"X-API-Key": "k-alice", "X-User-Id": "root", "X-User-Role": "admin"}
            tickets = client.get(f"{API}/tickets", headers=spoofed).json()
            assert {t["requester"] for t in tickets} == {"alice.johnson"}
    finally:
        container.close()


def test_unsafe_settings_are_rejected(tmp_path):
    with pytest.raises(ValidationError, match="AUTH_ENABLED"):
        make_settings(tmp_path, app_env="production")
    with pytest.raises(ValidationError, match="API_KEYS"):
        make_settings(tmp_path, auth_enabled=True)
    with pytest.raises(ValidationError, match="CHUNK_OVERLAP"):
        make_settings(tmp_path, chunk_size=200, chunk_overlap=200)
