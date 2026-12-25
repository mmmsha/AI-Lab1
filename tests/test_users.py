"""User CRUD tests."""

from __future__ import annotations

from fastapi.testclient import TestClient


def test_export_requires_authentication(client: TestClient) -> None:
    response = client.get("/users/me/export")
    assert response.status_code == 401


def test_export_only_own_data(
    client: TestClient,
    user_headers: dict[str, str],
    agent_headers: dict[str, str],
    user_token: str,
) -> None:
    users = client.get("/users", headers=user_headers).json()["items"]
    agent_id = next(u["id"] for u in users if u["email"] == "agent@example.com")
    ticket = client.post(
        "/tickets",
        headers=user_headers,
        json={"title": "Export test", "description": "Private details", "assignee_id": agent_id},
    )
    assert ticket.status_code == 201
    ticket_id = ticket.json()["id"]
    comment = client.post(
        f"/tickets/{ticket_id}/comments",
        headers=agent_headers,
        json={"body": "Agent note", "is_internal": True},
    )
    assert comment.status_code == 201

    response = client.get(f"/users/me/export?user_id={agent_id}", headers=user_headers)
    assert response.status_code == 200
    assert response.headers["content-type"] == "application/json"
    assert response.headers["content-disposition"] == 'attachment; filename="my-data.json"'
    assert response.headers["cache-control"] == "no-store"
    data = response.json()
    assert data["profile"] == next(u for u in users if u["email"] == "user@example.com")
    assert any(t["id"] == ticket_id for t in data["tickets"])
    assert all(t["requester_id"] == data["profile"]["id"] for t in data["tickets"])
    assert all(c["author_id"] == data["profile"]["id"] for c in data["comments"])
    for secret in ("password", "user1234", "token", user_token, "agent@example.com", "Agent note"):
        assert secret not in response.text

    agent_response = client.get("/users/me/export", headers=agent_headers)
    assert agent_response.status_code == 200
    agent_data = agent_response.json()
    assert all(t["id"] != ticket_id for t in agent_data["tickets"])
    assert any(
        c["ticket_id"] == ticket_id and c["body"] == "Agent note"
        for c in agent_data["comments"]
    )
    assert "Private details" not in agent_response.text


def test_list_users_paginated(client: TestClient, admin_headers: dict[str, str]) -> None:
    resp = client.get("/users?page=1&page_size=10", headers=admin_headers)
    assert resp.status_code == 200
    body = resp.json()
    assert body["page"] == 1
    assert body["page_size"] == 10
    assert body["total"] >= 3
    assert any(item["email"] == "admin@example.com" for item in body["items"])


def test_create_user_as_admin(client: TestClient, admin_headers: dict[str, str]) -> None:
    resp = client.post(
        "/users",
        headers=admin_headers,
        json={
            "email": "newhire@example.com",
            "full_name": "New Hire",
            "department": "Engineering",
            "role": "agent",
            "password": "supersecret",
        },
    )
    assert resp.status_code == 201
    body = resp.json()
    assert body["email"] == "newhire@example.com"
    assert body["role"] == "agent"


def test_create_user_requires_admin(client: TestClient, user_headers: dict[str, str]) -> None:
    resp = client.post(
        "/users",
        headers=user_headers,
        json={
            "email": "x@example.com",
            "full_name": "Nope",
            "role": "requester",
            "password": "supersecret",
        },
    )
    assert resp.status_code == 403


def test_create_user_duplicate_email(
    client: TestClient, admin_headers: dict[str, str]
) -> None:
    payload = {
        "email": "dup@example.com",
        "full_name": "First",
        "role": "requester",
        "password": "supersecret",
    }
    first = client.post("/users", headers=admin_headers, json=payload)
    assert first.status_code == 201
    second = client.post("/users", headers=admin_headers, json=payload)
    assert second.status_code == 409


def test_get_user_not_found(client: TestClient, admin_headers: dict[str, str]) -> None:
    resp = client.get("/users/999999", headers=admin_headers)
    assert resp.status_code == 404


def test_update_user(client: TestClient, admin_headers: dict[str, str]) -> None:
    create = client.post(
        "/users",
        headers=admin_headers,
        json={
            "email": "promoteme@example.com",
            "full_name": "Promote Me",
            "role": "requester",
            "password": "supersecret",
        },
    )
    user_id = create.json()["id"]
    resp = client.put(
        f"/users/{user_id}",
        headers=admin_headers,
        json={"role": "agent", "department": "Operations"},
    )
    assert resp.status_code == 200
    body = resp.json()
    assert body["role"] == "agent"
    assert body["department"] == "Operations"
