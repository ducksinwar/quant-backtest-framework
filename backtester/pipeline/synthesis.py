"""The synthesis stage: rules that mechanically extend a day's decisions.

Runs after the signal emits its action groups and before order conversion.
Synthesis may only **add**: every rule returns newly created groups, which the
action-group log stamps and the working set absorbs.  Removal and replacement
are deliberately out of scope (design_notes §3.8).
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, Callable

from backtester.pipeline.actions import PROVENANCE_SIGNAL

if TYPE_CHECKING:  # pragma: no cover - annotations only
    from backtester.pipeline.actions import (
        ActionGroupRecord,
        AggregationContext,
    )


@dataclass(frozen=True)
class SynthesisRule:
    """One synthesis rule: the name its emissions are stamped with, and the
    callable that produces them."""

    name: str
    fn: Callable          # fn(records, ctx) -> list[ActionGroup]

    def __post_init__(self):
        if not isinstance(self.name, str) or not self.name:
            raise ValueError("SynthesisRule.name must be a non-empty string")
        if self.name == PROVENANCE_SIGNAL:
            raise ValueError(
                f"synthesis rule {self.fn!r} is named {self.name!r}; "
                f"{PROVENANCE_SIGNAL!r} is reserved for the signal's own "
                f"emissions. Give the rule a distinct name."
            )
        if not callable(self.fn):
            raise TypeError(
                f"SynthesisRule.fn must be callable, got {type(self.fn).__name__}"
            )


class Synthesis:
    """Runs the rule chain and returns the complete record set for the day.

    A rule is :class:`SynthesisRule` -- a declared ``name`` plus a callable
    ``fn(records, ctx) -> list[ActionGroup]`` returning only newly created
    groups, with ``action_group_id`` / ``emission_date`` / ``provenance``
    unset; the log stamps them, and it stamps ``provenance`` with the declared
    name -- so the label identifies the emitter, not what the emitter claims.

    ``records`` is **day-scoped** — the groups emitted or synthesised for the
    loop day, including days on which the signal emitted nothing.
    ``ctx.action_group_log`` is **run-cumulative**: it also holds every earlier
    loop day's records.  A rule that needs history must filter by
    ``emission_date``; a rule that wants today's decisions uses ``records``.

    Rules are stateless: a function of the arguments plus immutable
    configuration.  Any scratch is local to a single rule invocation —
    ``Synthesis.run`` owns only the ``working`` tuple.  A rule's whole batch is
    appended in one call, so the log sees one emission per rule per day.

    Names are declared, not resolved: they must be distinct, and none may be
    :data:`PROVENANCE_SIGNAL` -- the provenance label has to identify exactly
    one emitter, so the signal's own label is reserved and a rule declared with
    it is rejected here rather than producing two emitters with one name.
    """

    def __init__(self, rules: tuple[SynthesisRule, ...] = ()) -> None:
        self._rules = tuple(rules)
        for rule in self._rules:
            if not isinstance(rule, SynthesisRule):
                raise TypeError(
                    f"synthesis rule {rule!r} is not a SynthesisRule; a rule "
                    f"is SynthesisRule(name, fn)"
                )
        names = tuple(rule.name for rule in self._rules)
        duplicates = sorted({name for name in names if names.count(name) > 1})
        if duplicates:
            raise ValueError(
                f"synthesis rule names must be distinct; {duplicates!r} name "
                f"more than one rule, so provenance cannot identify the "
                f"emitter"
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
            working += ctx.action_group_log.append_many(
                list(rule.fn(working, ctx)), ctx.date, provenance=rule.name
            )
        return working
