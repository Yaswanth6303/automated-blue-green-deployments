import time

from app.hub import Hub
from app.models import RequestResult


def make_result(started, ok):
    return RequestResult(ts=started, ok=ok, status=200 if ok else None, slot="blue" if ok else None,
                         version=None, pod=None, latency_ms=0, error=None if ok else "timeout")


def test_timed_out_requests_count_when_they_finish():
    hub = Hub()
    for _ in range(20):
        hub.add_result(make_result(time.time() - 1.01, ok=False))  # sent more than a second ago

    stats = hub.stats_now()

    assert stats.rps == 20
    assert stats.success_pct == 0
