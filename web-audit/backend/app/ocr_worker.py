from __future__ import annotations

import threading

from .core.config import Settings
from .services.ocr_job_service import (
    claim_next_ocr_job,
    cleanup_ocr_jobs,
    process_claimed_ocr_job,
    recover_interrupted_ocr_jobs,
)
from .services.resource_capacity import calculate_worker_capacity, resource_snapshot


def run_worker(config: dict[str, object] | None = None, stop_event: threading.Event | None = None) -> None:
    worker_config = config or Settings.from_environment().as_flask_config()
    stop = stop_event or threading.Event()
    running: dict[str, threading.Thread] = {}
    recover_interrupted_ocr_jobs(worker_config)

    while not stop.is_set():
        running = {job_id: thread for job_id, thread in running.items() if thread.is_alive()}
        cleanup_ocr_jobs(worker_config)
        capacity = calculate_worker_capacity(worker_config, resource_snapshot(), len(running))
        while len(running) < capacity:
            job_id = claim_next_ocr_job(worker_config)
            if not job_id:
                break
            thread = threading.Thread(
                target=process_claimed_ocr_job,
                args=(job_id, worker_config),
                name=f"pdf-ocr-{job_id[:8]}",
                daemon=False,
            )
            running[job_id] = thread
            thread.start()
            capacity = calculate_worker_capacity(worker_config, resource_snapshot(), len(running))
        stop.wait(float(worker_config.get("HEAVY_WORKER_POLL_SECONDS", 0.5)))

    for thread in running.values():
        thread.join()


def main() -> None:
    try:
        run_worker()
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
