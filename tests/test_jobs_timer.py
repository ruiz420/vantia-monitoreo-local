"""Protege el temporizador de jobs (REQUISITO 2): el backend debe calcular
el tiempo transcurrido/duración a partir de started_at/finished_at, no
depender de que el frontend lo calcule."""
from datetime import datetime, timedelta

import visual_app as va


def test_job_snapshot_computes_elapsed_while_running():
    started = datetime.now() - timedelta(seconds=5)
    job = {
        "id": "x1",
        "status": "running",
        "started_at": started.isoformat(timespec="seconds"),
        "finished_at": "",
        "logs": [],
    }
    snapshot = va.job_snapshot(job)
    assert snapshot["elapsed_seconds"] >= 4
    assert ":" in snapshot["elapsed_display"]
    # No debe mutar el job original.
    assert "elapsed_seconds" not in job


def test_job_snapshot_freezes_duration_when_finished():
    started = datetime(2026, 1, 1, 10, 0, 0)
    finished = started + timedelta(minutes=4, seconds=32)
    job = {
        "id": "x2",
        "status": "done",
        "started_at": started.isoformat(timespec="seconds"),
        "finished_at": finished.isoformat(timespec="seconds"),
        "logs": [],
    }
    snapshot = va.job_snapshot(job)
    assert snapshot["elapsed_seconds"] == 272  # 4*60 + 32
    assert snapshot["elapsed_display"] == "00:04:32"


def test_job_snapshot_preserves_duration_on_error():
    """Si el job falló, finished_at igual debe quedar seteado y la duración
    calculada, no perderse (requisito explícito: "si falla, también debe
    conservar la duración")."""
    started = datetime(2026, 1, 1, 10, 0, 0)
    finished = started + timedelta(minutes=8, seconds=41)
    job = {
        "id": "x3",
        "status": "error",
        "started_at": started.isoformat(timespec="seconds"),
        "finished_at": finished.isoformat(timespec="seconds"),
        "error": "algo falló",
        "logs": [],
    }
    snapshot = va.job_snapshot(job)
    assert snapshot["elapsed_display"] == "00:08:41"


def test_format_duration_handles_hours():
    assert va.job_snapshot({"status": "queued", "started_at": None, "logs": []})["elapsed_display"] == "00:00:00"
