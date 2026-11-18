"""CalcService process handling without node: a hung process times out, and the next call starts a fresh one."""
import sys

import pytest

from pipeline.calc.service import CalcError, CalcService

HANG = [sys.executable, "-c", "import time; time.sleep(60)"]
ECHO = [sys.executable, "-c",
        "import sys, json\nfor ln in sys.stdin:\n    print(json.dumps({'ok': True, 'id': json.loads(ln)['id']}), flush=True)"]


def test_a_hung_calc_times_out_and_restarts_on_the_next_call():
    s = CalcService(timeout=0.3)
    s._cmd = HANG
    with pytest.raises(CalcError, match="no answer"):
        s.calc({}, {}, {})
    assert s._proc is None
    s._cmd = ECHO
    try:
        assert s.calc({}, {}, {})["ok"] is True
    finally:
        s.close()
