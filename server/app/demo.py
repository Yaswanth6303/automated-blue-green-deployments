"""The Simulate button: run a fixed series of real scenarios, one after another.

Every step is a normal scenario run on the real cluster. The last one is meant to fail, to
show the automatic rollback, so each step says which result to expect. Stopping never kills
a playbook halfway: the current step finishes first.
"""

import asyncio
import contextlib
import logging
from collections.abc import Awaitable, Callable
from dataclasses import dataclass

from app.models import RunView, SimulationView

log = logging.getLogger(__name__)

PAUSE_S = 3.0
READY_TIMEOUT_S = 30.0
POLL_S = 0.25


@dataclass(frozen=True)
class DemoStep:
    scenario_id: str
    expect_ok: bool = True
    expect_reason: str = ""  # a meant-to-fail step must fail with this in its reason


STEPS = [
    DemoStep("reset"),
    DemoStep("release"),
    DemoStep("kill-pod"),
    DemoStep("rollback"),
    # "rolled back to" comes from release.yml: any other failure isn't the one we want to show.
    DemoStep("release-post-switch-fail", expect_ok=False, expect_reason="rolled back to"),
]


class DemoRunner:
    def __init__(
        self,
        launch: Callable[[str], Awaitable[RunView]],
        wait: Callable[[], Awaitable[RunView]],
        title_if_available: Callable[[str], str | None],  # None = can't run right now
        is_settled: Callable[[], bool],  # False while the last step is still having an effect
        on_change: Callable[[SimulationView], None],
        record: Callable[[str, str, str], None],
        steps: list[DemoStep] = STEPS,
        pause_s: float = PAUSE_S,
        ready_timeout_s: float = READY_TIMEOUT_S,
    ):
        self._launch = launch
        self._wait = wait
        self._title_if_available = title_if_available
        self._is_settled = is_settled
        self._on_change = on_change
        self._record = record
        self._steps = steps
        self._pause_s = pause_s
        self._ready_timeout_s = ready_timeout_s
        self._stop = asyncio.Event()
        self._task: asyncio.Task | None = None
        self.view = SimulationView(total=len(steps))

    @property
    def active(self) -> bool:
        return self.view.active

    def start(self) -> SimulationView:
        self._stop.clear()
        self._set(active=True, step=1, title=None, stopping=False, ok=None, message=None)
        self._record("info", "run", f"Simulation started: {len(self._steps)} steps")
        self._task = asyncio.create_task(self._run(), name="demo")
        return self.view

    def stop(self) -> SimulationView:
        """Finish the current step, then stop."""
        if self.active and not self._stop.is_set():
            self._stop.set()
            self._set(stopping=True)
        return self.view

    async def close(self) -> None:
        """The server is stopping: don't start another step."""
        if self._task is not None:
            self._task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await self._task
        if self.active:
            self._finish("warning", False, f"Simulation interrupted at step {self.view.step} of {len(self._steps)}: "
                                           "the server is stopping")

    def _set(self, **changes) -> None:
        self.view = self.view.model_copy(update=changes)
        self._on_change(self.view)

    def _finish(self, level: str, ok: bool, message: str) -> None:
        self._record(level, "run", message)
        self._set(active=False, stopping=False, title=None, ok=ok, message=message)

    async def _run(self) -> None:
        try:
            await self._run_steps()
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            log.exception("simulation crashed")
            self._finish("error", False, f"Simulation stopped: {exc}")

    async def _run_steps(self) -> None:
        total = len(self._steps)
        for number, step in enumerate(self._steps, start=1):
            if number > 1:
                await self._pause()  # lets the viewer see the result
                await self._wait_until(self._is_settled)
            if self._stop.is_set():
                self._finish("warning", False, f"Simulation stopped by you after step {number - 1} of {total}")
                return
            self._set(step=number, title=None)
            title = await self._wait_until(lambda: self._title_if_available(step.scenario_id))
            if self._stop.is_set():
                self._finish("warning", False, f"Simulation stopped by you after step {number - 1} of {total}")
                return
            if title is None:
                self._finish("error", False, f"Simulation stopped at step {number} of {total}: "
                                             f"“{step.scenario_id}” didn't become available")
                return
            self._set(title=title)
            await self._launch(step.scenario_id)
            run = await self._wait()
            if bool(run.ok) != step.expect_ok or step.expect_reason not in (run.reason or ""):
                if run.ok:
                    result = "should have failed but succeeded"
                else:
                    what = "failed" if step.expect_ok else "didn't fail the way it was meant to"
                    result = f"{what} ({run.reason or 'no reason given'})"
                self._finish("error", False, f"Simulation stopped at step {number} of {total}: “{run.title}” {result}")
                return
        self._finish("success", True, f"Simulation finished: all {total} steps went as planned, "
                                      "including the release that was meant to fail")

    async def _pause(self) -> None:
        with contextlib.suppress(TimeoutError):
            await asyncio.wait_for(self._stop.wait(), self._pause_s)

    async def _wait_until[T](self, check: Callable[[], T]) -> T:
        """Poll until `check` gives a truthy answer, the user stops the simulation or time runs out."""
        deadline = asyncio.get_running_loop().time() + self._ready_timeout_s
        while not (answer := check()) and not self._stop.is_set() and asyncio.get_running_loop().time() < deadline:
            await asyncio.sleep(POLL_S)
        return answer
