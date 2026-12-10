"""Worker wiring: every scheduled job and every dispatched task name exists and routes to a consumed queue."""

import fnmatch
import pathlib
import re

import yaml

from app.workers.celery_app import celery_app

ROOT = pathlib.Path(__file__).resolve().parents[3]


def _queue(task: str) -> str:
    for pattern, route in celery_app.conf.task_routes.items():
        if fnmatch.fnmatch(task, pattern):
            return str(route["queue"])
    return str(celery_app.conf.task_default_queue)


def _consumed_queues() -> set[str]:
    compose = yaml.safe_load((ROOT / "docker-compose.yml").read_text())
    queues: set[str] = set()
    for svc in compose["services"].values():
        cmd = svc.get("command") or []
        if "worker" in cmd and "-Q" in cmd:
            queues |= set(cmd[cmd.index("-Q") + 1].split(","))
    return queues


def test_beat_schedule_references_registered_tasks() -> None:
    celery_app.loader.import_default_modules()
    for name, entry in celery_app.conf.beat_schedule.items():
        assert entry["task"] in celery_app.tasks, name


def test_every_task_routes_to_a_queue_a_compose_worker_consumes() -> None:
    celery_app.loader.import_default_modules()
    consumed = _consumed_queues()
    tasks = [t for t in celery_app.tasks if t.startswith("sentinel.")]
    assert len(tasks) >= 12
    for t in tasks:
        assert _queue(t) in consumed, t


def test_dispatched_task_names_exist() -> None:
    celery_app.loader.import_default_modules()
    app_dir = ROOT / "backend" / "app"
    names = set()
    for f in app_dir.rglob("*.py"):
        names |= set(re.findall(r'send_task\(\s*"([a-z_.]+)"', f.read_text()))
    assert names, "expected send_task call sites"
    for n in names:
        assert n in celery_app.tasks, n


def test_remediation_execution_is_not_redelivered_after_a_crash() -> None:
    celery_app.loader.import_default_modules()
    assert celery_app.tasks["sentinel.actions.execute"].acks_late is False
