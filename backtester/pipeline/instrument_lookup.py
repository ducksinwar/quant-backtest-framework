"""One refusal for an instrument with no asset-class config.

Shared by four call sites -- ``execution._probe``,
``order_conversion._new_order_leg``, ``engine/pnl.py`` and ``engine/risk.py`` --
so the message cannot drift between them.  It imports nothing, so ``engine``
may import it downward and ``pipeline`` may use it in place.
"""


def require_asset_class_config(configs, asset_class, instrument):
    """The config for this instrument, or a refusal naming both halves."""
    key = (asset_class, instrument)
    if key not in configs:
        raise ValueError(
            f"Unknown instrument: asset_class={asset_class!r} "
            f"instrument={instrument!r}"
        )
    return configs[key]
