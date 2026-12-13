"""Reading the state of an AmneziaWG hop interface — M43.1.

WHAT: the two ``awg show`` subcommands that give a hop interface's latest handshake and
      byte counters, and the pure function that reduces their output to three numbers.
WHY:  a hop whose two ends both answer on their ports can still be dead, and that is the
      failure that costs every entry user their exit at once. Only the transport knows
      which tool states it.
HOW:  ``latest-handshakes`` and ``transfer`` each print one line per peer, led by the peer's
      public key. ``reads`` keeps the newest handshake and the sums and drops everything
      else, so what leaves this module is an aggregate and no key survives it.

      ASKED OF A HOP END ONLY. ``serving.py`` beside this refuses these very subcommands
      because on a user-facing interface a handshake time is a connection record. A hop
      interface's one peer is the far node, and the health code picks the interface by the
      row's recorded purpose; a caller that pointed this at a user-facing interface would
      be breaking the charter in its own call site, which is where a reviewer can see it.
"""

from edge.registry import HopQuestion, HopReading, ServingAnswer

# ``{name}`` is the config's name, which for this family is also the interface's.
HANDSHAKES = ("awg", "show", "{name}", "latest-handshakes")
TRANSFER = ("awg", "show", "{name}", "transfer")


def _columns(answer: ServingAnswer) -> list[list[str]] | None:
    """Each non-blank line split on whitespace, or ``None`` for a command that failed."""
    if answer.exit_status != 0:
        return None
    return [line.split() for line in answer.output.splitlines() if line.strip()]


def reads(handshakes: ServingAnswer, transfer: ServingAnswer) -> HopReading | None:
    """The interface's aggregate reading, or ``None`` when either answer is unusable.

    Pure. A line that does not parse makes the whole reading ``None`` rather than being
    skipped: a counter summed over a partial table is a wrong number that reads as a
    right one. An interface with no peers reads as no handshake and zero bytes, which is
    a dead hop and is reported as one by the caller.
    """
    shaken = _columns(handshakes)
    moved = _columns(transfer)
    if shaken is None or moved is None:
        return None
    try:
        epochs = [int(line[1]) for line in shaken]
        received = sum(int(line[1]) for line in moved)
        sent = sum(int(line[2]) for line in moved)
    except (IndexError, ValueError):
        return None
    newest = max((epoch for epoch in epochs if epoch > 0), default=None)
    return HopReading(latest_handshake=newest, received_bytes=received, sent_bytes=sent)


QUESTION = HopQuestion(handshakes=HANDSHAKES, transfer=TRANSFER, reads=reads)
