import os
from celery import Celery

broker_url = os.getenv("CELERY_BROKER_URL")
result_backend = os.getenv("CELERY_RESULT_BACKEND")

if not broker_url or not result_backend:
    raise RuntimeError(
        "CELERY_BROKER_URL and CELERY_RESULT_BACKEND must be configured."
    )

celery_app = Celery(
    "rag_system",
    broker=broker_url,
    backend=result_backend,
    include=["tasks.rag_tasks"],
)

celery_app.conf.update(
    task_serializer="json",
    result_serializer="json",
    accept_content=["json"],
    task_track_started=True,
    task_acks_late=True,
    task_reject_on_worker_lost=True,
    worker_prefetch_multiplier=1,
    result_expires=86400,
    broker_connection_retry_on_startup=True,
    task_default_queue="rag",
    timezone="UTC",
    enable_utc=True,
)


# RabbitMQ compatibility: disable transient remote-control reply queues.
celery_app.conf.update(
    worker_enable_remote_control=False,
    worker_send_task_events=False,
)
