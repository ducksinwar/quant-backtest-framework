"""The synthesis stage: rules that mechanically extend a day's decisions.

Runs after the signal emits its action groups and before order conversion.
Synthesis may only **add**: every rule returns newly created groups, which the
action-group log stamps and the working set absorbs.  Removal and replacement
are deliberately out of scope (design_notes §3.8).
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Callable

if TYPE_CHECKING:  # pragma: no cover - annotations only
    from backtester.pipeline.actions import (
        ActionGroupRecord,
        AggregationContext,
    )


class Synthesis:
    """Runs the rule chain and returns the complete record set for the day.

    A rule is ``rule(records, ctx) -> list[ActionGroup]`` returning only newly
    created groups, with ``action_group_id`` / ``emission_date`` unset; the log
    stamps them.

    ``records`` is **day-scoped** — the groups emitted or synthesised for the
    loop day, including days on which the signal emitted nothing.
    ``ctx.action_group_log`` is **run-cumulative**: it also holds every earlier
    loop day's records.  A rule that needs history must filter by
    ``emission_date``; a rule that wants today's decisions uses ``records``.

    Rules are stateless: a function of the arguments plus immutable
    configuration.  Any scratch is local to a single rule invocation —
    ``Synthesis.run`` owns only the ``working`` tuple.
    """

    def __init__(self, rules: tuple[Callable, ...] = ()) -> None:
        self._rules = tuple(rules)
        for rule in self._rules:
            if not callable(rule):
                raise TypeError(
                    f"synthesis rule {rule!r} is not callable; a rule is "
                    f"rule(records, ctx) -> list[ActionGroup]"
                )

    def run(
        self,
        records: tuple[ActionGroupRecord, ...],
        ctx: AggregationContext,
    ) -> tuple[ActionGroupRecord, ...]:
        """Return the day's records after every rule has run.

        The input records are never re-appended.  Each rule sees the working
        set extended by the previous rules, and the live log already holds the
        records those rules appended.
        """
        working = tuple(records)
        for rule in self._rules:
            # A rule returns *unstamped groups*; the log stamps each into a
            # record, which extends the working set.
            for group in list(rule(working, ctx)):
                working += (ctx.action_group_log.append(group, ctx.date),)
        return working
