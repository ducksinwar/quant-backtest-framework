"""The append-only action-group log.

One :class:`ActionGroupLog` per backtest run.  Emission appends a record; the
record's facts are then written exactly once by ``ActionGroupRecord.finalize``
-- nothing is ever removed, and the accessors return the live records so the
facts are visible (see the types-and-ownership block in
:mod:`backtester.pipeline.actions`).

**The emitter is stated, not inferred.**  ``provenance`` is an argument on
both write methods: the caller says who is emitting, the log records it and
interprets nothing.  The log owns the identifiers and the date; identity
belongs to whoever hands the group over.

One index makes the *global* lookups cheap: by ``action_group_id`` (the
primary index).  Records are append-ordered, which is also emission order (the
loop emits once per day, in day order), and retrieval by id is O(1).  Scope
lookups -- ``by_structure`` and ``by_trade`` -- are **scans** over the records,
because a scope has two ways in: an action that names it, and a finalized fill
map that contains it.  The second is written after the append, so an
append-time index would be incomplete; a scan needs no update protocol.

**Per-scope lookup.**  A record answers a scope lookup when **either** one of
its actions names the id **or** its finalized ``per_action_fill_status``
contains it.  A record appears **once**, in emission order, even if several
actions reference the same id.  A creation ActionGroup (no structure, no
trade) names neither, so before ``finalize`` it is reachable by
``action_group_id`` only; afterwards its fill map -- the ids the commit minted
-- makes it findable.

**Sealed after the run.**  ``freeze()`` turns the log read-only: the engine
seals both logs when a run finishes, so a finished run's history cannot grow.
Sealing is idempotent and legal on an empty log: a cold start rebuilds a log
from restored records and then seals it.

**No strategy scoping.**  A run has one signal, so no record carries a
per-strategy identifier and the log has no per-strategy index or view.  The
signal receives this log directly (see ``BaseSignal.generate_action_groups``);
the append-only convention is therefore a convention, not a structural
guarantee: a signal can call ``log.append()``.
"""

from __future__ import annotations

import uuid
from dataclasses import replace

from backtester.pipeline.actions import ActionGroup, ActionGroupRecord


class ActionGroupLog:
    """Append-only record of every emitted ActionGroup.

    One id index (:meth:`record_for`) and two scope scans
    (:meth:`by_structure`, :meth:`by_trade`).
    """

    def __init__(self):
        self._records: list[ActionGroupRecord] = []
        self._by_action_group_id: dict[str, ActionGroupRecord] = {}
        self._sealed = False

    @classmethod
    def from_records(cls, records) -> "ActionGroupLog":
        """Rebuild an unsealed log from restored records, in order.

        Records are stored as given in their already-finalized state: this
        never calls ``append`` or ``finalize``.  Raises ``TypeError`` for a
        non-``ActionGroupRecord`` item, ``ValueError`` for a missing or
        duplicated ``action_group_id``.
        """
        log = cls()
        for record in records:
            if not isinstance(record, ActionGroupRecord):
                raise TypeError(
                    f"ActionGroupLog.from_records expects "
                    f"ActionGroupRecord items, got "
                    f"{type(record).__name__}"
                )
            action_group_id = record.action_group.action_group_id
            if action_group_id is None:
                raise ValueError(
                    "ActionGroupLog.from_records requires a stamped "
                    "action_group_id"
                )
            if action_group_id in log._by_action_group_id:
                raise ValueError(
                    f"duplicate action_group_id {action_group_id!r} in records"
                )
            log._records.append(record)
            log._by_action_group_id[action_group_id] = record
        return log

    # --- writing --------------------------------------------------------

    def freeze(self) -> None:
        """Seal the log: a finished run's history is read-only."""
        self._sealed = True

    def append(
        self,
        group: ActionGroup,
        emission_date: str,
        *,
        provenance: str,
    ) -> ActionGroupRecord:
        """Record *group* as emitted on *emission_date* and return its record.

        The log owns every identifier a signal must leave unset -- it stamps
        ``action_group_id`` (``uuid4().hex``), ``emission_date``, one
        ``action_id`` per action, and ``provenance``, group and actions
        together in a single ``replace``.  A signal that set any of them is a
        bug, not a preference, so this raises instead of silently overwriting.

        *provenance* is required and keyword-only: the caller states the
        emitter, and the log records it without interpreting it.  There is no
        default because a default would have to guess, and a guess is a
        fabricated identity indistinguishable from a real one.  It is
        keyword-only because the two adjacent ``str`` parameters validate
        identically, so a positional swap would write the date as the emitter
        and raise nothing.
        """
        if self._sealed:
            raise RuntimeError(
                f"{type(self).__name__} is sealed; a run's log is written once"
            )
        if group.action_group_id is not None:
            raise ValueError(
                f"action_group_id is assigned by the log at emission, not by "
                f"the signal (got {group.action_group_id!r})"
            )
        if group.emission_date is not None:
            raise ValueError(
                f"emission_date is assigned by the log at emission, not by "
                f"the signal (got {group.emission_date!r})"
            )
        for action in group.actions:
            if action.action_id is not None:
                raise ValueError(
                    f"action_id is assigned by the log at emission, not by "
                    f"the signal (got {action.action_id!r})"
                )
        if not isinstance(emission_date, str) or not emission_date:
            raise ValueError(
                "emission_date must be a non-empty ISO date string"
            )
        if not isinstance(provenance, str) or not provenance:
            raise ValueError(
                f"provenance must be a non-empty string, got {provenance!r}"
            )

        stamped = replace(
            group,
            action_group_id=uuid.uuid4().hex,
            emission_date=emission_date,
            actions=tuple(
                replace(action, action_id=uuid.uuid4().hex)
                for action in group.actions
            ),
        )
        # ``provenance`` cannot ride the ``replace``: ``ActionGroup.__post_init__``
        # rejects every non-``None`` value, which is exactly what makes a
        # signal-declared provenance impossible.  The log is the one writer, so
        # it sets the sealed field itself.
        object.__setattr__(stamped, "provenance", provenance)
        if stamped.action_group_id in self._by_action_group_id:  # pragma: no cover
            raise RuntimeError(
                f"duplicate action_group_id {stamped.action_group_id!r} -- "
                f"uuid4 collision"
            )

        record = ActionGroupRecord(action_group=stamped)
        self._records.append(record)
        self._by_action_group_id[stamped.action_group_id] = record
        return record

    def append_many(
        self, groups, emission_date: str, *, provenance: str
    ) -> tuple[ActionGroupRecord, ...]:
        """Append a day's patch under one emitter name, preserving its order."""
        return tuple(
            self.append(g, emission_date, provenance=provenance)
            for g in groups
        )

    # --- reading --------------------------------------------------------

    def __len__(self) -> int:
        return len(self._records)

    def __iter__(self):
        return iter(self._records)

    @property
    def records(self) -> tuple[ActionGroupRecord, ...]:
        """Every record, in emission order (live references, not copies)."""
        return tuple(self._records)

    def record_for(self, action_group_id: str) -> ActionGroupRecord | None:
        """The record for *action_group_id*, or ``None`` if never emitted."""
        return self._by_action_group_id.get(action_group_id)

    def by_structure(self, structure_id: str) -> tuple[ActionGroupRecord, ...]:
        """Every record that addressed or committed to *structure_id*.

        In emission order, each record once.  A record qualifies when one of
        its actions names the structure **or** its finalized
        ``per_action_fill_status`` holds the id under any trade -- a creating
        group names no structure at all, so the fill map is what binds an
        action to the structure it created.

        O(records) per call; no structure index is kept.  If it becomes hot,
        the fix is a cache **inside this log**, never a second record type.
        """
        found: list[ActionGroupRecord] = []
        for record in self._records:
            addressed = any(
                action.structure_id == structure_id
                for action in record.action_group.actions
            )
            committed = any(
                structure_id in structure_fills
                for per_action in record.per_action_fill_status.values()
                for structure_fills in per_action.values()
            )
            if addressed or committed:
                found.append(record)
        return tuple(found)

    def by_trade(self, trade_id: str) -> tuple[ActionGroupRecord, ...]:
        """Every record that addressed or committed to *trade_id*.

        In emission order, each record once.  Trade-scoped history for
        cooldown / scaling rules (e.g. "have I already extended this trade this
        week").  A record qualifies when one of its actions names the trade
        **or** its finalized ``per_action_fill_status`` contains it -- a
        creating group names no trade, so the fill map is what binds an action
        to the trade it created.

        O(records) per call; no trade index is kept.  If it becomes hot, the
        fix is a cache **inside this log**, never a second record type.
        """
        found: list[ActionGroupRecord] = []
        for record in self._records:
            addressed = any(
                action.trade_id == trade_id
                for action in record.action_group.actions
            )
            committed = any(
                trade_id in per_action
                for per_action in record.per_action_fill_status.values()
            )
            if addressed or committed:
                found.append(record)
        return tuple(found)
