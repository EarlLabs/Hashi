"""WHAT: exercise two automatic dumps that finish in the same UTC second.
WHY: both can report success even when the second replaces the first archive.
HOW: run the dump command in a disposable checkout with synthetic payloads and
a clock that advances one second when the writer waits.
"""

import gzip
import os
import shutil
import subprocess
from pathlib import Path


def test_two_automatic_dumps_in_one_second(tmp_path):
    root = Path(__file__).resolve().parents[2]
    for name in ("scripts/backup.sh", "scripts/lib/env-file-gate.sh", "deploy/backup/upload.py"):
        target = tmp_path / name
        target.parent.mkdir(exist_ok=True, parents=True)
        shutil.copy(root / name, target)

    def stub(name, body):
        path = tmp_path / name
        path.write_text("#!/bin/sh\n" + body)
        path.chmod(0o700)

    stub("docker", """
case "$*" in
  *" preflight") exit 10 ;;
  *" pg_dump "*) printf %s "$PAYLOAD" ;;
  *" --entrypoint sh control "*) cat ;;
esac
""")
    stub("date", 'cat "$CLOCK"\n')
    stub("sleep", 'echo 20300101T000001Z > "$CLOCK"\n')
    clock = tmp_path / "clock"
    clock.write_text("20300101T000000Z\n")
    fixture = tmp_path / "fixture.env"
    fixture.touch()
    env = dict(PATH=f"{tmp_path}:{os.defpath}", CLOCK=str(clock), ENV_FILE=str(fixture))
    for payload in ("first", "second"):
        subprocess.run([tmp_path / "scripts/backup.sh", "dump"], check=True,
                       env={**env, "PAYLOAD": payload}, capture_output=True, timeout=10)
    artifacts = sorted((tmp_path / "backups").iterdir())
    assert [p.name for p in artifacts] == [
        "hashi-20300101T000000Z.sql.gz.age", "hashi-20300101T000001Z.sql.gz.age",
    ]
    assert [gzip.decompress(p.read_bytes()) for p in artifacts] == [b"first", b"second"]
