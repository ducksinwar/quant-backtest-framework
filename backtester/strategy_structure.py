import math


class StrategyStructure:
    """A structure's `entry_date` is the date it first opened — the start of its
    `daily_total_pnl`.  A trade's `entry_date` is its first structure's
    `entry_date`; later structures (via extend) have their own later
    `entry_date`.  Roll lineage is not carried by a distinct entry-date field:
    when roll lands (planned), it is a synthesis rule that emits
    `[UNWIND(old), NEW-extend(new)]` in one ActionGroup with `intent="roll"`,
    and commit performs the roll-specific writes (`entry_date` inheritance, P&L
    concatenation, `replaces_structure_id` on the new structure).

    Sizes change only through `apply_deltas`, which applies one executed signed
    delta per leg together with the price it executed at.  The caller writes no
    execution price into `current_price` beforehand: that field is the leg's
    mark.  The anchor and the proportional rule live in conversion
    (`order_conversion`); the structure has no notion of a modification size
    and never reconstructs a position from an action.
    """

    def __init__(
        self,
        structure_id: str,
        legs: list,
        tags: list[str] | None = None,
    ):
        self.structure_id = structure_id
        self.legs = list(legs)
        self.tags = tags
        self.entry_date: str | None = None

    def open(self, date: str):
        """Set the structure's entry date once, on first open.

        `entry_date` is the start of the structure's `daily_total_pnl`; it
        equals `Trade.entry_date` for the trade's first structure, and is later
        for structures added via extend. Under the roll special case (planned),
        commit may explicitly set `entry_date` to the predecessor structure's
        value; this is the only case where `entry_date` differs from the
        structure's actual open date.
        """
        if self.entry_date is None:
            self.entry_date = date

    def apply_deltas(self, leg_deltas) -> None:
        """Apply per-leg size changes with the price each one executed at.

        ``leg_deltas`` holds one ``(signed_delta, price)`` pair per leg, in leg
        order.  ``price`` is used only to re-weight ``entry_price`` when the
        position grows; a reduction leaves ``entry_price`` alone.
        ``current_price`` is the leg's mark and is never read or written here.
        """
        leg_deltas = tuple(leg_deltas)
        if len(leg_deltas) != len(self.legs):
            raise ValueError(
                f"structure {self.structure_id!r} has {len(self.legs)} legs but "
                f"{len(leg_deltas)} deltas were supplied"
            )
        plans = []
        for leg, pair in zip(self.legs, leg_deltas):
            if not isinstance(pair, (tuple, list)) or len(pair) != 2:
                raise TypeError(
                    f"structure {self.structure_id!r} leg {leg.leg_id!r} needs "
                    f"a (delta, price) pair, got {pair!r}"
                )
            delta, price = pair
            if not isinstance(price, (int, float)):
                raise TypeError(
                    f"structure {self.structure_id!r} leg {leg.leg_id!r} needs "
                    f"a numeric price, got {price!r}"
                )
            old = leg.current_size
            if old == 0.0:
                raise RuntimeError(
                    f"structure {self.structure_id!r} leg {leg.leg_id!r} is "
                    f"flat; apply_deltas cannot open a position"
                )
            if math.isclose(delta, -old, rel_tol=1e-9):
                plans.append((leg, old, 0.0, delta, price))
                continue
            new = old + delta
            if (new > 0) != (old > 0):
                raise RuntimeError(
                    f"a delta of {delta} would flip structure "
                    f"{self.structure_id!r} leg {leg.leg_id!r} from {old} to "
                    f"{new}; a flip is two actions in one group"
                )
            plans.append((leg, old, new, delta, price))
        for leg, old, new, delta, price in plans:
            if new != 0.0 and abs(new) > abs(old):
                leg.entry_price = (
                    leg.entry_price * abs(old) + price * abs(delta)
                ) / abs(new)
            leg.current_size = new

    @property
    def is_flat(self) -> bool:
        return all(leg.current_size == 0.0 for leg in self.legs)

    def __repr__(self) -> str:
        return f"StrategyStructure(id={self.structure_id!r}, legs={len(self.legs)})"
