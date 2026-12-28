import asyncio
from pathlib import Path

import pytest

from app.runner import PlaybookRunner, RunInProgress, parse_line
from app.scenarios import SCENARIOS

FAKE = Path(__file__).parent / "fake_playbook.sh"


def test_parse_task_line():
    line = "TASK [verify_slot : Wait for rollout] ******************************"

    assert parse_line(line) == ("task", "Wait for rollout")


def test_parse_task_line_without_role():
    assert parse_line("TASK [Require a version] *****") == ("task", "Require a version")


def test_parse_announce_tasks_are_skipped():
    assert parse_line("TASK [deploy_slot : Announce deploy] *****") is None


def test_parse_step_from_debug_msg():
    assert parse_line('    "msg": "STEP: switching to green"') == ("step", "switching to green")


def test_parse_step_from_list_msg():
    assert parse_line('        "STEP: live=blue v1",') == ("step", "live=blue v1")


def test_parse_reason_from_fatal():
    line = 'fatal: [localhost]: FAILED! => {"changed": false, "msg": "REASON: smoke test failed (3/10 ok)"}'

    assert parse_line(line) == ("reason", "smoke test failed (3/10 ok)")


def test_parse_reason_from_error_summary():
    line = "[ERROR]: Task failed: Action failed: REASON: smoke test failed (0/10 ok)"

    assert parse_line(line) == ("reason", "smoke test failed (0/10 ok)")


def test_parse_strips_ansi():
    assert parse_line('\x1b[0;32m    "msg": "STEP: ok"\x1b[0m') == ("step", "ok")


def test_parse_ignores_template_source_lines():
    assert parse_line('     msg: "STEP: rollback requested ({{ live_slot }})"') is None


def test_parse_irrelevant_line_none():
    assert parse_line("ok: [localhost]") is None
    assert parse_line("") is None


def fake_command(playbook, extra_vars):
    return ["bash", str(FAKE)]


async def wait_finished(events, timeout=5.0):
    async with asyncio.timeout(timeout):
        while not any(e["type"] == "run_finished" for e in events):
            await asyncio.sleep(0.01)


async def test_run_streams_and_finishes(tmp_path):
    events = []
    runner = PlaybookRunner(tmp_path, events.append, command=fake_command)

    run = await runner.start(SCENARIOS["release"], {"version": "v2"})
    await wait_finished(events)

    assert run.scenario_id == "release"
    types = [e["type"] for e in events]
    assert types[0] == "run_started"
    assert types[-1] == "run_finished"
    steps = [(e["kind"], e["text"]) for e in events if e["type"] == "run_step"]
    assert steps == [
        ("task", "Apply deployment app-green"),
        ("step", "deploying v2 to green"),
        ("reason", "smoke test failed (3/10 ok)"),
    ]
    assert sum(1 for e in events if e["type"] == "run_log") == 5
    finished = events[-1]["run"]
    assert finished.ok is False
    assert finished.reason == "smoke test failed (3/10 ok)"
    assert finished.finished_at is not None
    assert runner.active is None


async def test_second_start_raises_run_in_progress(tmp_path):
    events = []
    runner = PlaybookRunner(tmp_path, events.append, command=lambda p, v: ["sleep", "1"])

    await runner.start(SCENARIOS["reset"], {})
    with pytest.raises(RunInProgress):
        await runner.start(SCENARIOS["release"], {"version": "v2"})

    await wait_finished(events)
    assert events[-1]["run"].ok is True


async def test_default_command_runs_playbook_with_json_vars(tmp_path):
    runner = PlaybookRunner(tmp_path, lambda e: None)

    cmd = runner.command("release.yml", {"version": "v2", "keep_previous": False})

    assert cmd == ["uv", "run", "ansible-playbook", "playbooks/release.yml",
                   "-e", '{"version": "v2", "keep_previous": false}']


async def test_missing_command_finishes_with_failure(tmp_path):
    events = []
    runner = PlaybookRunner(tmp_path, events.append, command=lambda p, v: ["/nonexistent/x"])

    await runner.start(SCENARIOS["reset"], {})
    await wait_finished(events)

    assert events[-1]["run"].ok is False
    assert runner.active is None


async def test_wait_returns_the_finished_run(tmp_path):
    runner = PlaybookRunner(tmp_path, lambda e: None, command=fake_command)

    started = await runner.start(SCENARIOS["release"], {"version": "v2"})
    finished = await runner.wait()

    assert finished.id == started.id
    assert finished.ok is False and finished.reason == "smoke test failed (3/10 ok)"


async def test_very_long_output_lines_are_fine(tmp_path):
    events = []
    command = ["bash", "-c", "head -c 300000 /dev/zero | tr '\\0' x; echo; echo done"]
    runner = PlaybookRunner(tmp_path, events.append, command=lambda p, v: command)

    await runner.start(SCENARIOS["reset"], {})
    finished = await runner.wait()

    assert finished.ok is True
    assert [len(e["line"]) for e in events if e["type"] == "run_log"] == [300000, 4]


async def test_drain_lets_the_playbook_finish(tmp_path):
    runner = PlaybookRunner(tmp_path, lambda e: None, command=lambda p, v: ["bash", "-c", "sleep 0.3; touch rolled-back"])
    await runner.start(SCENARIOS["release"], {})

    await runner.drain()

    assert (tmp_path / "rolled-back").exists()
    assert runner.active is None


async def test_drain_stops_a_stuck_playbook(tmp_path, monkeypatch):
    monkeypatch.setattr("app.runner.SHUTDOWN_WAIT_S", 0.1)
    runner = PlaybookRunner(tmp_path, lambda e: None, command=lambda p, v: ["bash", "-c", "sleep 60 & wait"])
    await runner.start(SCENARIOS["release"], {})

    async with asyncio.timeout(5):
        await runner.drain()

    assert (await runner.wait()).ok is False
