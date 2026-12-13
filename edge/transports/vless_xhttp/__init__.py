"""VLESS over XHTTP with Reality — the transport M45 makes the entry's one way in.

XHTTP carries a tunnel as ordinary HTTP/2 requests and responses, padded, rather
than as TLS inside TLS. That inner-TLS pattern is what gives Reality + Vision away
on the networks the owner measured on 2026-12-13 (``spec/milestones/M45.md``), and
it is the one thing this package changes: the outer disguise is still Reality,
borrowing a real TLS server's handshake.

Like every transport here it is one directory and nothing else; nothing outside
these files mentions "xhttp". See ``edge/registry.py`` for the contract.
"""
