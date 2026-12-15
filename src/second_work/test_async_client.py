import asyncio
import base64
from pathlib import Path

from client import APIClient, TaskExecutionError


async def main():
    file_path = Path(__file__).parent / "test.docx"

    payload = base64.b64encode(file_path.read_bytes()).decode("ascii")

    api = APIClient("http://127.0.0.1:5010", "admin", "secret")

    # Укажи ID существующего клиента из SQLite.
    client_id = 1

    try:
        print("Отправка задачи...")

        response = await api.execute_task_async(
            payload=payload, client=client_id, tags="stage2-test"
        )

        print("Задача успешно выполнена!")
        print("Статус:", response["state"])
        print("ID Response:", response["id"])
        print("Результат:")
        print(response["output"][:500])

    except TaskExecutionError as error:
        print("Задача завершилась ошибкой:", error)


if __name__ == "__main__":
    asyncio.run(main())
