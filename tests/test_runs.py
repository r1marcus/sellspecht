# SPDX-License-Identifier: AGPL-3.0-or-later
import pytest

from sellspecht.lock import AlreadyRunning, InstanceLock
from sellspecht.runs import PhaseResult, RunLog


def test_record_and_last(store):
    log = RunLog(store)
    log.record(PhaseResult("work", "enrich", "red", "Login abgelaufen", {"n": 1}))
    last = log.last(1)[0]
    assert last["status"] == "red" and last["reason"] == "Login abgelaufen" and last["counts"] == {"n": 1}


def test_invalid_status():
    with pytest.raises(ValueError):
        PhaseResult("work", "enrich", "green")


def test_lock_exclusive(tmp_path):
    path = tmp_path / "a.lock"
    with InstanceLock(path):
        with pytest.raises(AlreadyRunning):
            with InstanceLock(path):
                pass
    with InstanceLock(path):
        pass
