from edge.registry import ConfigFormat, Layer4, TransportMeta


def test_legacy_positional_hop_matches():
    """HT-1: positional peer matches do not opt a profile into the new-hop default."""
    meta = TransportMeta(
        "example", "udp", False, frozenset({Layer4.UDP}), (1, 65535),
        (), ConfigFormat.XRAY_JSON, frozenset(), True, ("peer_setting",),
    )
    assert meta.hop_matched_params == ("peer_setting",)
    assert meta.preferred_new_hop is False
