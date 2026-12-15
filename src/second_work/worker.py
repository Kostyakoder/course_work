import argparse
import base64
import logging
import subprocess
import sys
import time
from pathlib import Path

from db_sqlite import SQLiteDB

BASE_DIR = Path(__file__).resolve().parent
CONVERTER_PATH = BASE_DIR / "converter.py"
OUTPUT_DIR = BASE_DIR / "outputs"

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)s %(message)s",
    stream=sys.stdout,
)
logger = logging.getLogger("task-worker")


def execute_task(task, database):
    task_id = task["id"]
    started = time.monotonic()

    logger.info("Задача %s: начало выполнения", task_id)

    html = ""
    failure = ""

    try:
        docx_data = base64.b64decode(task["payload"], validate=True)

        process = subprocess.run(
            [sys.executable, str(CONVERTER_PATH)],
            input=docx_data,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            check=True,
            timeout=120,
        )

        html = process.stdout.decode("utf-8", errors="replace")

        OUTPUT_DIR.mkdir(parents=True, exist_ok=True)

        output_file = OUTPUT_DIR / f"task_{task_id}.html"
        output_file.write_text(html, encoding="utf-8")

    except Exception as exc:
        failure = str(exc)
        logger.exception("Ошибка выполнения задачи %s", task_id)

    duration = int((time.monotonic() - started) * 1000)

    # ALT: выбор одного из двух альтернативных сценариев
    if not failure:

        response = database.create_response(html, "ok", "",
                                            task_id, 0, duration)

        database.update_task_state(task_id, "ok")

        logger.info(
            "Задача %s: успешно завершена; " "response_id=%s; duration=%d ms",
            task_id,
            response["id"],
            duration,
        )

        return response

    else:

        response = database.create_response("", "error", failure,
                                            task_id, 0, duration)

        database.update_task_state(task_id, "error")

        logger.error("Задача %s завершилась ошибкой: %s", task_id, failure)

        return None


def run_worker(interval, database=None, stop_event=None):

    database = database or SQLiteDB(BASE_DIR / "app.db")

    logger.info("Фоновый процесс запущен")

    while stop_event is None or not stop_event.is_set():

        logger.info("Проверка очереди задач")

        task = database.claim_next_task()

        while task is not None:

            logger.info("Получена задача %s", task["id"])

            execute_task(task, database)

            task = database.claim_next_task()

        logger.info("Невыполненных задач нет. " "Ожидание %s сек.", interval)

        if stop_event is not None:
            stop_event.wait(interval)
        else:
            time.sleep(interval)

    logger.info("Фоновый процесс остановлен")


def main():
    parser = argparse.ArgumentParser(
        description="Фоновое выполнение DOCX → HTML")
    parser.add_argument(
        "N",
        nargs="?",
        type=float,
        default=5,
        help="интервал проверки очереди в секундах (по умолчанию 5)",
    )
    args = parser.parse_args()
    if args.N <= 0:
        parser.error("N должен быть больше нуля")
    run_worker(args.N)


if __name__ == "__main__":
    main()
