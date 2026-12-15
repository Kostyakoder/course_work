import json
from urllib.parse import urlsplit, urlunsplit

import aiohttp
import requests
from requests.auth import HTTPBasicAuth


class TaskExecutionError(RuntimeError):
    def __init__(self, task_id, failure, response=None):
        self.task_id = task_id
        self.failure = failure
        self.response = response
        super().__init__(f"Задача {task_id} завершилась ошибкой: {failure}")


class APIClient:
    def __init__(self, base_url, username, password):
        self.base_url = base_url.rstrip("/")
        self.username = username
        self.password = password
        self.auth = HTTPBasicAuth(username, password)

    def create_client(self, ip, locale, platform):
        return requests.post(
            f"{self.base_url}/private/api/v3/register/client",
            json={"ip": ip, "locale": locale, "platform": platform},
            auth=self.auth,
        )

    def delete_client(self, id):
        return requests.delete(
            f"{self.base_url}/private/api/v3/discard/client/{id}",
            auth=self.auth
        )

    def get_all_clients(self):
        return requests.get(
            f"{self.base_url}/private/api/v3/browse/client", auth=self.auth
        )

    def get_client_by_id(self, id):
        return requests.get(
            f"{self.base_url}/private/api/v3/show/client",
            params={"id": id},
            auth=self.auth,
        )

    def create_task(self, payload, client, tags, state=None):
        data = {"payload": payload, "client": client, "tags": tags}
        if state is not None:
            data["state"] = state
        return requests.post(
            f"{self.base_url}/private/api/v3/register/task",
            json=data, auth=self.auth
        )

    def delete_task(self, id):
        return requests.delete(
            f"{self.base_url}/private/api/v3/discard/task/{id}",
            auth=self.auth
        )

    def get_all_tasks(self, client):
        return requests.get(
            f"{self.base_url}/private/api/v3/browse/task/{client}",
            auth=self.auth
        )

    def get_task_by_id(self, id):
        return requests.get(
            f"{self.base_url}/private/api/v3/show/task",
            params={"id": id},
            auth=self.auth,
        )

    def get_all_responses(self, task):
        return requests.get(
            f"{self.base_url}/private/api/v3/browse/response/{task}",
            auth=self.auth
        )

    def get_response_by_id(self, id):
        return requests.get(
            f"{self.base_url}/private/api/v3/show/response",
            params={"id": id},
            auth=self.auth,
        )

    def report(self):
        return requests.get(
            f"{self.base_url}/private/api/v3/browse/report", auth=self.auth
        )

    async def execute_task_async(self, payload, client, tags, timeout=180):
        http_url = f"{self.base_url}/private/api/v3/register/task"
        timeout_config = aiohttp.ClientTimeout(total=timeout)
        basic_auth = aiohttp.BasicAuth(self.username, self.password)

        async with aiohttp.ClientSession(
            timeout=timeout_config, auth=basic_auth
        ) as session:
            async with session.post(
                http_url,
                json={"payload": payload, "client": client, "tags": tags},
            ) as response:
                body = await response.text()
                if response.status >= 400:
                    raise RuntimeError(
                        f"Ошибка регистрации задачи HTTP "
                        f"{response.status}: {body}"
                    )
                try:
                    task = json.loads(body)
                    task_id = int(task["id"])
                except (ValueError, KeyError, TypeError) as exc:
                    raise RuntimeError(
                        f"API вернул некорректный ответ о задаче: {body}"
                    ) from exc

            parts = urlsplit(self.base_url)
            ws_scheme = "wss" if parts.scheme == "https" else "ws"
            ws_url = urlunsplit(
                (
                    ws_scheme,
                    parts.netloc,
                    f"/private/api/v3/task/{task_id}/ws",
                    "",
                    "",
                )
            )

            async with session.ws_connect(ws_url, heartbeat=20) as websocket:
                async for message in websocket:
                    if message.type == aiohttp.WSMsgType.TEXT:
                        try:
                            update = json.loads(message.data)
                        except json.JSONDecodeError as exc:
                            raise RuntimeError(
                                "Получено некорректное сообщение WebSocket"
                            ) from exc

                        if update.get("error"):
                            raise RuntimeError(update["error"])

                        state = update.get("state")
                        if state == "ok":
                            result = update.get("response")
                            if not result:
                                raise RuntimeError(
                                    f"Задача {task_id} "
                                    f"завершена без записи Response"
                                )
                            return result
                        if state == "error":
                            result = update.get("response") or {}
                            raise TaskExecutionError(
                                task_id,
                                result.get("failure") or "Неизвестная ошибка",
                                result,
                            )
                    elif message.type in (
                        aiohttp.WSMsgType.CLOSED,
                        aiohttp.WSMsgType.CLOSE,
                    ):
                        break
                    elif message.type == aiohttp.WSMsgType.ERROR:
                        raise RuntimeError(f"Ошибка WebSocket: "
                                           f"{websocket.exception()}")

        raise RuntimeError(
            f"WebSocket закрылся до получения результата задачи {task_id}"
        )
