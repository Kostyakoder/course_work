import asyncio
import base64
import importlib
import json
import os
import sys
from pathlib import Path

import pytest

PROJECT_DIR = Path(__file__).resolve().parent
ROOT_DIR = PROJECT_DIR.parent.parent
if str(PROJECT_DIR) not in sys.path:
    sys.path.insert(0, str(PROJECT_DIR))

from db_sqlite import SQLiteDB
from client import APIClient, TaskExecutionError


@pytest.fixture()
def api_module(tmp_path, monkeypatch):
    """Поднимает Flask test client на отдельной временной SQLite-базе."""
    monkeypatch.setenv("APP_DB", str(tmp_path / "test_api.db"))
    monkeypatch.setenv("API_USERNAME", "admin")
    monkeypatch.setenv("API_PASSWORD", "secret")

    # Перезагрузка нужна, чтобы модуль создал SQLiteDB с временным путём.
    sys.modules.pop("api", None)
    module = importlib.import_module("api")
    module.db = SQLiteDB(tmp_path / "test_api.db")
    module.app.config["TESTING"] = True
    with module.app.test_client() as test_client:
        yield module, test_client


@pytest.fixture()
def auth():
    return ("admin", "secret")


def create_test_client(http, auth):
    response = http.post(
        "/private/api/v3/register/client",
        json={"ip": "127.0.0.1", "locale": "ru", "platform": "pytest"},
        headers={
            "Authorization": "Basic "
            + __import__("base64").b64encode(f"{auth[0]}:{auth[1]}".encode()).decode()
        },
    )
    assert response.status_code == 200
    return response.get_json()["id"]


def test_client_crud_and_auth(api_module, auth):
    module, http = api_module
    headers = {"Authorization": "Basic " + base64.b64encode(b"admin:secret").decode()}

    # Без авторизации защищённый endpoint недоступен.
    assert http.get("/private/api/v3/browse/client").status_code == 401

    created = http.post(
        "/private/api/v3/register/client",
        json={"ip": "127.0.0.1", "locale": "ru", "platform": "pytest"},
        headers=headers,
    )
    assert created.status_code == 200
    client_id = created.get_json()["id"]

    assert http.get("/private/api/v3/browse/client", headers=headers).status_code == 200
    assert (
        http.get(
            f"/private/api/v3/show/client?id={client_id}", headers=headers
        ).status_code
        == 200
    )
    assert http.get("/private/api/v3/show/client", headers=headers).status_code == 400
    assert (
        http.get("/private/api/v3/show/client?id=999999", headers=headers).status_code
        == 404
    )

    assert (
        http.delete(
            f"/private/api/v3/discard/client/{client_id}", headers=headers
        ).status_code
        == 200
    )
    assert (
        http.delete(
            "/private/api/v3/discard/client/999999", headers=headers
        ).status_code
        == 404
    )


def test_task_and_response_routes(api_module):
    module, http = api_module
    headers = {"Authorization": "Basic " + base64.b64encode(b"admin:secret").decode()}
    client = module.db.create_client("127.0.0.1", "ru", "pytest")["id"]

    # Обязательные поля и проверка типов.
    assert (
        http.post("/private/api/v3/register/task", json={}, headers=headers).status_code
        == 400
    )
    assert (
        http.post(
            "/private/api/v3/register/task",
            json={"payload": "", "client": client, "tags": "x"},
            headers=headers,
        ).status_code
        == 400
    )
    assert (
        http.post(
            "/private/api/v3/register/task",
            json={"payload": "abc", "client": True, "tags": "x"},
            headers=headers,
        ).status_code
        == 400
    )
    assert (
        http.post(
            "/private/api/v3/register/task",
            json={"payload": "abc", "client": 999999, "tags": "x"},
            headers=headers,
        ).status_code
        == 404
    )

    created = http.post(
        "/private/api/v3/register/task",
        json={"payload": "YWJj", "client": client, "tags": "pytest", "state": "ok"},
        headers=headers,
    )
    assert created.status_code == 200
    task_id = created.get_json()["id"]
    assert created.get_json()["state"] == "idle"  # клиент не задаёт состояние

    assert (
        http.get(f"/private/api/v3/browse/task/{client}", headers=headers).get_json()[
            0
        ]["id"]
        == task_id
    )
    assert (
        http.get(f"/private/api/v3/show/task?id={task_id}", headers=headers).status_code
        == 200
    )
    assert http.get("/private/api/v3/show/task", headers=headers).status_code == 400
    assert (
        http.get("/private/api/v3/show/task?id=999999", headers=headers).status_code
        == 404
    )

    response = module.db.create_response(
        "<p>ok</p>", "ok", "", task_id, cache_hit=0, duration=1
    )
    assert (
        http.get(
            f"/private/api/v3/browse/response/{task_id}", headers=headers
        ).get_json()[0]["id"]
        == response["id"]
    )
    assert (
        http.get(
            f"/private/api/v3/show/response?id={response['id']}", headers=headers
        ).status_code
        == 200
    )
    assert http.get("/private/api/v3/show/response", headers=headers).status_code == 400
    assert (
        http.get("/private/api/v3/show/response?id=999999", headers=headers).status_code
        == 404
    )
    assert http.get("/private/api/v3/browse/report", headers=headers).status_code == 200

    assert (
        http.delete(
            f"/private/api/v3/discard/task/{task_id}", headers=headers
        ).status_code
        == 200
    )
    assert (
        http.delete("/private/api/v3/discard/task/999999", headers=headers).status_code
        == 404
    )


def test_required_json_rejects_non_object(api_module):
    module, http = api_module
    headers = {"Authorization": "Basic " + base64.b64encode(b"admin:secret").decode()}
    response = http.post(
        "/private/api/v3/register/client",
        data=json.dumps(["not", "an", "object"]),
        content_type="application/json",
        headers=headers,
    )
    assert response.status_code == 400
    assert response.is_json


def test_sqlite_claim_queue_and_missing_records(tmp_path):
    db = SQLiteDB(tmp_path / "db.sqlite")
    assert db.get_client_by_id(123) == "Client not found"
    assert db.delete_client(123) == "Client not found"
    assert db.get_task_by_id(123) == "Task not found"
    assert db.delete_task(123) == "Task not found"
    assert db.get_response_by_id(123) == "Response not found"
    assert db.claim_next_task() is None

    client_id = db.create_client("127.0.0.1", "ru", "pytest")["id"]
    task = db.create_task("YWJj", client_id, "test")
    claimed = db.claim_next_task()
    assert claimed["id"] == task["id"]
    assert claimed["state"] == "working"
    assert db.update_task_state(task["id"], "ok") is True
    assert db.update_task_state(999, "ok") is False
    assert db.get_all_tasks()[0]["state"] == "ok"


def test_worker_success_and_invalid_base64(tmp_path, monkeypatch):
    import worker

    db = SQLiteDB(tmp_path / "worker.sqlite")
    client_id = db.create_client("127.0.0.1", "ru", "pytest")["id"]
    monkeypatch.setattr(worker, "OUTPUT_DIR", tmp_path / "outputs")

    converter = tmp_path / "converter_stub.py"
    converter.write_text(
        "import sys; sys.stdin.buffer.read(); sys.stdout.write('<p>converted</p>')",
        encoding="utf-8",
    )
    monkeypatch.setattr(worker, "CONVERTER_PATH", converter)

    valid_task = db.create_task(base64.b64encode(b"docx").decode(), client_id, "ok")
    result = worker.execute_task(valid_task, db)
    assert result["state"] == "ok"
    assert db.get_task_by_id(valid_task["id"])["state"] == "ok"
    assert (tmp_path / "outputs" / f"task_{valid_task['id']}.html").read_text() == (
        "<p>converted</p>"
    )

    invalid_task = db.create_task("%%%not-base64%%%", client_id, "bad")
    assert worker.execute_task(invalid_task, db) is None
    assert db.get_task_by_id(invalid_task["id"])["state"] == "error"
    assert db.get_responses_by_task(invalid_task["id"])[0]["state"] == "error"


def test_worker_run_stops_when_event_is_set(tmp_path):
    import threading
    import worker

    db = SQLiteDB(tmp_path / "worker_stop.sqlite")
    event = threading.Event()
    event.set()
    worker.run_worker(0.01, database=db, stop_event=event)
