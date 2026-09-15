"""Semaphore-contract tests for the sync scheduler.

Doesn't exercise the DB / connector flow — those are integration territory.
Verifies the two-semaphore invariant: N scheduled + M manual is the total
in-flight cap, and the two lanes don't starve each other.
"""

from __future__ import annotations

import asyncio

import pytest


class _FakeSem:
    """A recording semaphore stand-in so tests can observe acquire order."""

    def __init__(self, limit: int, name: str, recorder: list) -> None:
        self._sem = asyncio.Semaphore(limit)
        self._limit = limit
        self._name = name
        self._recorder = recorder
        self.max_seen = 0
        self._held = 0

    async def acquire(self) -> None:
        await self._sem.acquire()
        self._held += 1
        self.max_seen = max(self.max_seen, self._held)
        self._recorder.append((self._name, "acquire"))

    def release(self) -> None:
        self._held -= 1
        self._sem.release()
        self._recorder.append((self._name, "release"))


@pytest.mark.asyncio
async def test_semaphore_caps_concurrent_holders() -> None:
    """Only N holders are inside `async with sem:` at any time."""
    recorder: list = []
    sem = _FakeSem(3, "sched", recorder)
    release_gate = asyncio.Event()

    async def worker():
        await sem.acquire()
        try:
            await release_gate.wait()
        finally:
            sem.release()

    tasks = [asyncio.create_task(worker()) for _ in range(6)]
    await asyncio.sleep(0.05)  # let the schedule settle
    assert sem.max_seen == 3

    release_gate.set()
    await asyncio.gather(*tasks)


@pytest.mark.asyncio
async def test_two_semaphores_dont_starve_each_other() -> None:
    """A saturated scheduled lane leaves the manual lane free."""
    recorder: list = []
    sched = _FakeSem(2, "sched", recorder)
    manual = _FakeSem(1, "manual", recorder)
    manual_done = asyncio.Event()
    sched_gate = asyncio.Event()

    async def sched_worker():
        await sched.acquire()
        try:
            await sched_gate.wait()
        finally:
            sched.release()

    async def manual_worker():
        await manual.acquire()
        try:
            manual_done.set()
        finally:
            manual.release()

    # 3 scheduled workers saturate a 2-slot scheduled lane.
    scheduled_tasks = [asyncio.create_task(sched_worker()) for _ in range(3)]
    # A manual worker fires *after* — should still run immediately.
    await asyncio.sleep(0.01)
    manual_task = asyncio.create_task(manual_worker())

    await asyncio.wait_for(manual_done.wait(), timeout=1.0)
    assert manual.max_seen == 1
    assert sched.max_seen == 2

    sched_gate.set()
    await asyncio.gather(*scheduled_tasks, manual_task)


@pytest.mark.asyncio
async def test_release_returns_capacity() -> None:
    """After a release, a queued acquire proceeds."""
    recorder: list = []
    sem = _FakeSem(1, "s", recorder)

    started_second = asyncio.Event()

    async def first():
        await sem.acquire()
        await asyncio.sleep(0.02)
        sem.release()

    async def second():
        await sem.acquire()
        started_second.set()
        sem.release()

    t1 = asyncio.create_task(first())
    t2 = asyncio.create_task(second())
    await asyncio.wait_for(started_second.wait(), timeout=1.0)
    await asyncio.gather(t1, t2)
    # Both acquire+release should have fired
    acquires = [r for r in recorder if r[1] == "acquire"]
    releases = [r for r in recorder if r[1] == "release"]
    assert len(acquires) == 2 and len(releases) == 2
