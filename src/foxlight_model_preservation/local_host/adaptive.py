"""Give an exact origin a head start, then permit one bounded challenger."""

from __future__ import annotations

import time
from collections.abc import Callable
from concurrent.futures import FIRST_COMPLETED, Future, ThreadPoolExecutor, wait
from queue import SimpleQueue

from ..operations import OperationCancelled, OperationControl, Progress
from ..transfer import SourcesExhausted

SAMPLE_SECONDS = 6.0
MINIMUM_FILE = 16 * 1024**2
# A planning estimate for an unmeasured alternate, not a measured link speed.
FAST_ALTERNATE = 64 * 1024**2


def slow(size: int, remaining: int, received: int, seconds: float, peak: float) -> bool:
    """Probe a long download if a fresh start could substantially beat it."""
    if seconds < SAMPLE_SECONDS or remaining <= 0:
        return False
    rate = received / seconds
    if remaining <= 30 * rate:
        return False
    if rate < max(8 * 1024**2, peak / 3):
        return True
    # For a steady origin, require a projected threefold improvement even
    # charging the challenger for the entire file, including any saved prefix.
    return remaining * FAST_ALTERNATE >= 3 * size * rate


def keep_both(size: int, kept: int, other: int, gained: int, other_gained: int) -> bool:
    """Give a challenger time only if it can plausibly finish first.

    Compare remaining work at the two observed rates. A resumed origin may
    have a substantial lead. Require a ten percent margin to pay for running
    both, but never abandon an alternative while the origin is stalled.
    """
    if gained <= 0 or other >= kept:
        return True
    return (size - kept) * other_gained * 10 > (size - other) * gained * 11


def compete(
    control: OperationControl,
    *,
    deadline: float,
    size: int,
    origin_base: Callable[[], int],
    origin: Callable[[OperationControl], str],
    alternate: Callable[[OperationControl], str],
    can_compete: Callable[[], bool],
    observe_alternate: Callable[[int], None] | None = None,
) -> str:
    """Return the first verified supplier. Only a source miss can lose quietly.

    Each worker owns its control and destination. Only this caller reports to
    the job observer. Join both workers even on cancellation or a late error.
    """
    updates: SimpleQueue[Progress] = SimpleQueue()
    primary = OperationControl(updates.put)
    extra: SimpleQueue[Progress] = SimpleQueue()
    secondary = OperationControl(extra.put)
    for worker in (primary, secondary):
        worker.limit_deadline(deadline)
    started = time.monotonic()
    received = sampled = hashed = 0
    resuming = False
    peak = 0.0
    tried = False
    parked = False
    other_bytes = 0
    comparison: tuple[float, int, int] | None = None
    with ThreadPoolExecutor(max_workers=2, thread_name_prefix="keep") as pool:
        first = pool.submit(origin, primary)
        active: set[Future[str]] = {first}
        winner: str | None = None
        try:
            while active:
                control.checkpoint()
                done, _ = wait(active, timeout=0.1, return_when=FIRST_COMPLETED)
                while not updates.empty():
                    progress = updates.get()
                    if progress.stage == "resuming":
                        if not resuming:
                            control.phase("resuming")
                        resuming = True
                    elif resuming:
                        resuming = False
                        control.phase("downloading")
                        sampled, started = received, time.monotonic()
                    control.advance(
                        received=progress.bytes_received - received,
                        hashed=progress.bytes_hashed - hashed,
                    )
                    hashed = progress.bytes_hashed
                    received = progress.bytes_received
                while not extra.empty():
                    other = extra.get()
                    other_bytes = other.bytes_received
                    if other_bytes and comparison is None:
                        comparison = (
                            time.monotonic(),
                            origin_base() + received,
                            other_bytes,
                        )
                    if observe_alternate is not None:
                        observe_alternate(other.bytes_received)
                for result in done:
                    active.remove(result)
                    try:
                        source = result.result()
                    except OperationCancelled:
                        if result is first or not parked:
                            raise
                    except SourcesExhausted:
                        if not active and winner is None:
                            raise
                    else:
                        if winner is None or source == "origin":
                            winner = source
                if winner is not None:
                    break
                # Allow discovery time. Once the second source is sending
                # bytes, avoid paying for a second full copy on a shared link
                # if it remains behind and isn't gaining on the original.
                if comparison is not None and len(active) == 2 and not parked:
                    began, head, tail = comparison
                    if time.monotonic() - began >= min(SAMPLE_SECONDS, 2.0):
                        kept = origin_base() + received
                        if not keep_both(
                            size, kept, other_bytes, kept - head, other_bytes - tail
                        ):
                            parked = True
                            secondary.cancel()
                        comparison = (
                            time.monotonic(),
                            origin_base() + received,
                            other_bytes,
                        )
                elapsed = time.monotonic() - started
                if (
                    not tried
                    and not resuming
                    and first in active
                    and elapsed >= SAMPLE_SECONDS
                ):
                    gained = received - sampled
                    if slow(
                        size, size - origin_base() - received, gained, elapsed, peak
                    ):
                        tried = True
                        if can_compete():
                            active.add(pool.submit(alternate, secondary))
                    peak = max(peak, gained / elapsed)
                    sampled, started = received, time.monotonic()
        finally:
            primary.cancel()
            secondary.cancel()
            for pending in active:
                try:
                    pending.result()
                except (OperationCancelled, SourcesExhausted):
                    pass
        control.checkpoint()
        if winner is None:
            raise SourcesExhausted("origin_unavailable")
        return winner
