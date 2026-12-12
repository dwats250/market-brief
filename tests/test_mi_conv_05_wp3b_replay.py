"""MI-CONVERGENCE-05 WP3b: the replay tool gives each edition only its strictly earlier editions, deterministically."""

import importlib.util
import json
import subprocess
import sys
from pathlib import Path

from tests.test_mi_conv_05_wp3b_depth import CANARY, edition, obs, state, two_clocks, watch

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("depth_replay", ROOT / "tools/depth/replay.py")
replay = importlib.util.module_from_spec(spec)
spec.loader.exec_module(replay)


def test_each_edition_sees_only_earlier_editions_and_output_is_byte_identical():
    a, b, c = two_clocks()
    future = edition(
        "HOURLY_1100",
        "2026-12-09T16:02:00+00:00",
        [obs("SPY-intraday", 9.99, "2026-12-09T16:01:00Z")],
        st=state(watches=[watch("w9", "2026-12-09T16:00:00+00:00", "2026-12-09T21:00:00+00:00", question=CANARY)]),
    )
    editions = [a, b, c, future]
    first = replay.replay(editions, "2026-12-09", "2026-12-09")
    again = replay.replay(editions, "2026-12-09", "2026-12-09")
    assert [json.dumps(v, sort_keys=True) for _, v in first] == [json.dumps(v, sort_keys=True) for _, v in again]
    assert CANARY not in json.dumps([v for e, v in first if e is not future], sort_keys=True)
    assert [v["earlier_used"] for _, v in first] == [0, 1, 2, 3]
    assert replay.replay(editions, "2026-12-10", "2026-12-11") == []
    text = replay.markdown(first, None)
    assert "2026-12-09 OPEN_30M" in text and replay.markdown(first, None) == text


def test_help_runs_without_arguments_that_touch_the_network():
    done = subprocess.run(
        [sys.executable, str(ROOT / "tools/depth/replay.py"), "--help"], capture_output=True, text=True
    )
    assert done.returncode == 0 and "--inputs" in done.stdout
