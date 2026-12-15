import json
import os
import sys
from pathlib import Path

from flask import Flask, abort, jsonify, request
from flask_httpauth import HTTPBasicAuth
from flask_sock import Sock
import time
from werkzeug.exceptions import HTTPException

from db_sqlite import SQLiteDB

BASE_DIR = Path(__file__).resolve().parent
DB_PATH = os.environ.get("APP_DB", str(BASE_DIR / "app.db"))
db = SQLiteDB(DB_PATH)
app = Flask(__name__)
app.config.update(
    USERNAME=os.environ.get("API_USERNAME", "admin"),
    PASSWORD=os.environ.get("API_PASSWORD", "secret"),
    TESTING=False,
)
auth = HTTPBasicAuth()
sock = Sock(app)


@app.errorhandler(HTTPException)
def handle_exception(exc):
    response = exc.get_response()
    response.data = json.dumps(
        {
            "code": exc.code,
            "name": exc.name,
            "description": exc.description,
        }
    )
    response.content_type = "application/json"
    return response


@auth.verify_password
def verify_password(username, password):
    return (username == app.config["USERNAME"]
            and password == app.config["PASSWORD"])


def required_json(*fields):
    data = request.get_json(silent=True)
    if (not isinstance(data, dict) or
            any(field not in data for field in fields)):
        abort(400, description="Missing required fields: " + ", ".join(fields))
    return data


@app.post("/private/api/v3/register/client")
@auth.login_required
def create_client():
    data = required_json("ip", "locale", "platform")
    return jsonify(db.create_client(
        data["ip"], data["locale"], data["platform"]
    )), 200


@app.delete("/private/api/v3/discard/client/<int:id>")
@auth.login_required
def delete_client(id):
    result = db.delete_client(id)
    if isinstance(result, str):
        abort(404, description=result)
    return jsonify({"status": "deleted", "id": result}), 200


@app.get("/private/api/v3/browse/client")
@auth.login_required
def get_all_clients():
    return jsonify(db.get_all_clients()), 200


@app.get("/private/api/v3/show/client")
@auth.login_required
def get_client_by_id():
    client_id = request.args.get("id", type=int)
    if client_id is None:
        abort(400, description="Missing id")
    result = db.get_client_by_id(client_id)
    if isinstance(result, str):
        abort(404, description=result)
    return jsonify(result), 200


@app.post("/private/api/v3/register/task")
@auth.login_required
def create_task():
    data = required_json("payload", "client", "tags")
    if not isinstance(data["payload"], str) or not data["payload"]:
        abort(400, description="payload must be a non-empty base64 string")
    if not isinstance(data["client"], int) or isinstance(data["client"], bool):
        abort(400, description="client must be an integer")
    if isinstance(db.get_client_by_id(data["client"]), str):
        abort(404, description="Client not found")

    task = db.create_task(data["payload"], data["client"], data["tags"])
    app.logger.info("Задача %s зарегистрирована со статусом idle", task["id"])
    return jsonify(task), 200


@app.delete("/private/api/v3/discard/task/<int:id>")
@auth.login_required
def delete_task(id):
    result = db.delete_task(id)
    if isinstance(result, str):
        abort(404, description=result)
    return jsonify({"status": "deleted", "id": result}), 200


@app.get("/private/api/v3/browse/task/<int:client>")
@auth.login_required
def get_all_tasks(client):
    return (
        jsonify([task for task in db.get_all_tasks()
                 if task["client"] == client]),
        200,
    )


@app.get("/private/api/v3/show/task")
@auth.login_required
def get_task_by_id():
    task_id = request.args.get("id", type=int)
    if task_id is None:
        abort(400, description="Missing id")
    result = db.get_task_by_id(task_id)
    if isinstance(result, str):
        abort(404, description=result)
    return jsonify(result), 200


@app.get("/private/api/v3/browse/response/<int:task>")
@auth.login_required
def get_all_responses(task):
    return jsonify(db.get_responses_by_task(task)), 200


@app.get("/private/api/v3/show/response")
@auth.login_required
def get_response_by_id():
    response_id = request.args.get("id", type=int)
    if response_id is None:
        abort(400, description="Missing id")
    result = db.get_response_by_id(response_id)
    if isinstance(result, str):
        abort(404, description=result)
    return jsonify(result), 200


@app.get("/private/api/v3/browse/report")
@auth.login_required
def report():
    return jsonify(db.query_report()), 200


@sock.route("/private/api/v3/task/<int:task_id>/ws")
def task_status_socket(websocket, task_id):
    """Передаёт клиенту изменения состояния задачи через WebSocket."""
    credentials = request.authorization
    if (
        credentials is None
        or credentials.username != app.config["USERNAME"]
        or credentials.password != app.config["PASSWORD"]
    ):
        websocket.close(reason="Unauthorized")
        return

    task = db.get_task_by_id(task_id)
    if isinstance(task, str):
        websocket.send(json.dumps({
            "error": "Task not found", "task_id": task_id
        }))
        websocket.close()
        return

    previous_state = None
    while True:
        task = db.get_task_by_id(task_id)
        if isinstance(task, str):
            websocket.send(json.dumps({"error": "Task not found",
                                       "task_id": task_id}))
            break

        state = task["state"]
        if state != previous_state:
            message = {"task_id": task_id, "state": state}
            if state in ("ok", "error"):
                responses = db.get_responses_by_task(task_id)
                message["response"] = responses[-1] if responses else None
            websocket.send(json.dumps(message, ensure_ascii=False))
            previous_state = state

        if state in ("ok", "error"):
            break
        time.sleep(0.2)

    websocket.close()


if __name__ == "__main__":
    if len(sys.argv) > 1:
        app.config["USERNAME"] = sys.argv[1]
    if len(sys.argv) > 2:
        app.config["PASSWORD"] = sys.argv[2]
    app.run(host="127.0.0.1", port=5013, use_reloader=False)
