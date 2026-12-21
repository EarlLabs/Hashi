"""Check which process the stand outage control can stop."""

import json
import os
import runpy
from pathlib import Path

import pytest

CUT = Path(__file__).resolve().parents[3] / ".e2e/private_cut_tcp.py"


@pytest.mark.parametrize("_rules", [None], ids=["HT-8 HT-10"])
def test_ht_8_ht_10_cut_selects_only_the_leaf_hop(tmp_path, _rules):
    """HT-8 HT-10: preserve the user listener and refuse ambiguous candidate processes."""
    choose = runpy.run_path(str(CUT))["candidate_pid"]
    processes = tmp_path / "proc"
    configs = tmp_path / "conf"
    configs.mkdir()
    for pid, port in ((101, 8443), (102, 18447), (103, 18447)):
        proc = processes / str(pid)
        proc.mkdir(parents=True)
        config = configs / f"{pid}.json"
        config.write_text(json.dumps({"inbounds": [{"port": port}]}))
        (proc / "cmdline").write_bytes(b"xray\0run\0-config\0" + os.fsencode(config) + b"\0")
        if pid == 102:
            assert choose(processes, configs) == pid
    with pytest.raises(ValueError):
        choose(processes, configs)
