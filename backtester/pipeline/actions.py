"""Action schema: the strategy-side description of *what a strategy wants*.

The pipeline is::

    signal -> list[ActionGroup] -> ActionGroupLog (id + emission date assigned)
           -> Synthesis.run(records, ctx)        (rules add groups; the log stamps)
           -> build_order_groups(records, ctx)
           -> tuple[OrderGroup, ...] -> the execution path

The object a signal emits is an :class:`ActionGroup`; the stage that turns it
into orders is **action group synthesis** (rules that mechanically extend the
day's decisions) followed by conversion, and its log is the
:class:`~backtester.pipeline.action_group_log.ActionGroupLog`.

**Who assigns what.**  A signal builds :class:`ActionGroup` objects with
``action_group_id=None`` and ``emission_date=None``; it owns neither identifier.
The backtester's daily loop assigns both when it appends the group to the
:class:`~backtester.pipeline.action_group_log.ActionGroupLog` at emission:
``action_group_id`` is a ``uuid.uuid4().hex`` string and ``emission_date`` is
:attr:`AggregationContext.date` (the loop asserts the two agree).  The log also
stamps one ``action_id`` onto each action and the group's ``provenance``:
``"signal"`` for a signal's own emissions, the rule's declared name for an
emission a synthesis rule produced.  A signal that sets any of them is a bug.

**Identity and scope.**  An Action names a book scope.  ``trade_id`` scopes a
trade-level operation (a NEW that extends an existing trade, or an UNWIND of a
whole trade); ``structure_id`` scopes a structure-level operation (an UNWIND of
one structure, or a partial add), which always also names its ``trade_id``; a
NEW that creates a trade and an UNWIND of the whole book carry neither.

**Structure vs trade.**  A structure is the atomic unit of *modification*: its
legs move in lockstep, so an operation never acts below a structure.  It is
*not* the unit of *creation*: a NEW opens a **trade** whose :class:`TradeSpec`
may contain multiple structures (scaling-in / grouping).  A multi-leg
instrument (call spread, vertical spread, calendar spread, straddle) is **one
structure with multiple legs**; every leg must share underlying,
``asset_class``, ``instrument`` and ``currency``, so a covered call or a collar
is two structures.

**Anchor leg.**  ``StructureSpec.legs[0]`` is the **anchor** leg.  A
modification size is expressed on the anchor; the other legs scale
proportionally.  This single convention is what lets the signed-size formula
below be stated on one number.

**Signed size.**  ``anchor_current`` is the anchor leg's signed book size.
The action size is a positive magnitude; the new anchor magnitude is
``|anchor_new| = |anchor_current| + (NEW ? +size : -size)`` and the
sign is re-applied: ``anchor_new = sign(anchor_current) * |anchor_new|``.
Direction is decided per leg: on **creation** ``LegSpec.side`` sets it; on
**modification** it is the action type against the leg's current signed size,
so an UNWIND buys on a short and sells on a long.

**Fractional policy (interim).**  An action keeps exact fractional values.
Conversion carries them into ``OrderLeg.quantity`` unchanged: equity uses
adjusted data and fractional shares are fine, so nothing rounds.  Lot rounding
is deferred; no lot-sizing config exists.  A future reduction that would zero
the size is refused at action construction (``size > 0``), not expressed as a
zero-sized modification.

**Append-only log, write-once facts.**  Append-only means *no record is ever
removed*, not that records are immutable: ``ActionGroupLog.append`` creates the
record, and the loop writes its ``outcome`` and ``per_action_fill_status``
exactly once through ``ActionGroupRecord.finalize``.  Accessors hand back live
references.
"""

from __future__ import annotations

from dataclasses import dataclass
from enum import Enum
from typing import TYPE_CHECKING

from backtester.pipeline.execution import ExecutionOutcome
from backtester.market.identifiers import ClassTicker, Ticker

if TYPE_CHECKING:  # pragma: no cover - typing only, avoids an import cycle
    from backtester.pipeline.action_group_log import ActionGroupLog
    from backtester.engine.config import BacktestConfig
    from backtester.market.calendar_provider import CalendarProvider
    from backtester.pipeline.execution_log import ExecutionGroupLog
    from backtester.book.position_book import PositionBook


class ActionType(str, Enum):
    """The action a patch asks for; 1:1 with the ``Action`` strings.

    The single-action subset implements ``NEW`` and ``UNWIND``.  ``ROLL`` is
    future engine-program surface (the engine still refuses it) and is not a
    member of this closed set.
    """

    NEW = "NEW"
    UNWIND = "UNWIND"


class Side(str, Enum):
    """Leg direction.  ``LONG`` keeps the size, ``SHORT`` negates it."""

    LONG = "LONG"
    SHORT = "SHORT"


#: The value the log stamps on a signal's own emissions.  It is the **only**
#: provenance constant: every other value is the declared name of the synthesis
#: rule that emitted the group, so there is no closed vocabulary to keep in
#: step with the rule set -- and no constant to go stale when a rule is
#: renamed.
PROVENANCE_SIGNAL = "signal"

#: Leg-dict keys that carry no contract identity and are therefore not part of
#: :class:`ContractSpec`: ``size`` and ``tags`` are carried by ``LegSpec``,
#: ``structure_id``/``leg_id`` are pure engine plumbing and are never re-emitted
#: by the converter.
LEG_DICT_INFRA_KEYS: frozenset[str] = frozenset(
    {"size", "tags", "structure_id", "leg_id"}
)

#: Every key :class:`ContractSpec` knows about, in converter emission order.
CONTRACT_SPEC_KEYS: tuple[str, ...] = (
    "class_ticker",
    "ticker",
    "underlying",
    "asset_class",
    "instrument",
    "multiplier",
    "currency",
)


@dataclass(frozen=True)
class ContractSpec:
    """Immutable copy of a leg dict's contract fields (no ``size``).

    ``params`` holds the instrument-specific extras (``strike``, ``expiry``,
    ``tenor``, ...) in their original insertion order, as ``(key, value)``
    pairs so the spec stays hashable and order-preserving.

    ``class_ticker`` is the reference-data key (the tradable product) and
    ``ticker`` the instrument symbol.  Both are required and typed, so the two
    cannot be swapped; the reference row is looked up by ``class_ticker``.

    ``underlying``, ``asset_class``, ``instrument``, ``multiplier`` and
    ``currency`` are **advisory hints** recording caller intent.  Reference
    data is authoritative for all five: the converter stamps ``Contract``
    identity from the instrument reference row and ignores these hints
    (design_notes §3.1).  All five default to ``None`` (no hint provided); a
    concrete value is resolved by the converter from reference data.
    """

    class_ticker: ClassTicker
    ticker: Ticker
    underlying: str | None = None
    asset_class: str | None = None
    instrument: str | None = None
    multiplier: float | None = None
    currency: str | None = None
    params: tuple[tuple[str, object], ...] = ()

    def __post_init__(self):
        if not isinstance(self.class_ticker, ClassTicker):
            raise TypeError(
                "ContractSpec.class_ticker must be a ClassTicker"
            )
        if not isinstance(self.ticker, Ticker):
            raise TypeError("ContractSpec.ticker must be a Ticker")
        if not self.class_ticker.value:
            raise ValueError(
                "ContractSpec.class_ticker must be a non-empty string"
            )
        if not self.ticker.value:
            raise ValueError("ContractSpec.ticker must be a non-empty string")
        if not isinstance(self.params, tuple):
            raise TypeError(
                "ContractSpec.params must be a tuple of (key, value) pairs"
            )
        reserved = set(CONTRACT_SPEC_KEYS) | LEG_DICT_INFRA_KEYS
        for key, _ in self.params:
            if not isinstance(key, str) or not key:
                raise ValueError(
                    "ContractSpec.params keys must be non-empty strings"
                )
            if key in reserved:
                raise ValueError(
                    f"ContractSpec.params must not hold the reserved leg-dict "
                    f"key {key!r}; it belongs to a named field."
                )

    @property
    def param_dict(self) -> dict:
        """The extras as a plain dict (insertion order preserved)."""
        return dict(self.params)


@dataclass(frozen=True)
class LegSpec:
    """One leg: what, which way, how much."""

    contract_spec: ContractSpec
    side: Side
    size: float | None
    tags: tuple[str, ...] = ()

    def __post_init__(self):
        object.__setattr__(self, "side", Side(self.side))
        object.__setattr__(self, "tags", tuple(self.tags or ()))
        if self.size is not None and not isinstance(self.size, (int, float)):
            raise TypeError(
                f"LegSpec.size must be a number or None, got "
                f"{type(self.size).__name__}"
            )
        if self.size is not None and self.size < 0:
            raise ValueError(
                "LegSpec.size must be non-negative; direction is carried by side"
            )

    @property
    def signed_size(self):
        """``size if LONG else -size`` (the converter's sign mapping)."""
        if self.size is None:
            return None
        return self.size if self.side is Side.LONG else -self.size


@dataclass(frozen=True)
class StructureSpec:
    """A structure's atomic content: its legs and its tags.

    ``legs[0]`` is the **anchor** leg (see the module docstring).  A content
    spec; legs are non-empty whenever this describes new content, validated by
    the owning :class:`Action`.  The structure's id is engine-assigned, so a
    content structure carries none -- a reference to an *existing* structure is
    what :attr:`Action.structure_id` is for.

    ``reference_price_date`` is the observation date of the reference price used
    to calculate the quantity (lots/shares) for this structure's legs.  ``None``
    if the signal sized by other means.
    """

    legs: tuple[LegSpec, ...] = ()
    tags: tuple[str, ...] = ()
    reference_price_date: str | None = None

    def __post_init__(self):
        object.__setattr__(self, "legs", tuple(self.legs or ()))
        object.__setattr__(self, "tags", tuple(self.tags or ()))
        for leg in self.legs:
            if not isinstance(leg, LegSpec):
                raise TypeError(
                    "StructureSpec.legs must hold LegSpec objects"
                )


@dataclass(frozen=True)
class TradeSpec:
    """A new trade's content: its structures and its trade-level tags.

    ``tags`` is the trade-level tag carrier; conversion does not copy it onto
    the orders, and the commit phase applies it when a new trade is created.
    """

    structures: tuple[StructureSpec, ...] = ()
    tags: tuple[str, ...] = ()

    def __post_init__(self):
        object.__setattr__(self, "structures", tuple(self.structures or ()))
        object.__setattr__(self, "tags", tuple(self.tags or ()))
        for structure in self.structures:
            if not isinstance(structure, StructureSpec):
                raise TypeError(
                    "TradeSpec.structures must hold StructureSpec objects"
                )


@dataclass(frozen=True)
class Action:
    """One action on one scope, with at most one content spec.

    Construction-time matrix (any unlisted shape is rejected fail-loud)::

        type    spec            trade_id    structure_id  size
        NEW     TradeSpec       --          --            --
        NEW     StructureSpec   set         --            --
        NEW     --              set         set           >0 (partial add)
        UNWIND  --              set         set           >0 (partial)
        UNWIND  --              set         set           --  (full)
        UNWIND  --              set         --            --
        UNWIND  --              --          --            --

    ``trade_id`` is required on every structure-scoped UNWIND, exactly as it is
    on a partial add; the converter validates it against the book.  A
    partial-unwind ``size`` upper bound (``< |anchor_current|``) is
    *conversion-time*: it needs the book, so it is not enforced here.

    ``action_id`` is minted by the log at emission, exactly like
    :attr:`ActionGroup.action_group_id`: a signal leaves it ``None``.  The
    field sits last so positional construction keeps its meaning.
    """

    type: ActionType
    spec: TradeSpec | StructureSpec | None = None
    trade_id: str | None = None
    structure_id: str | None = None
    size: float | None = None
    action_id: str | None = None      # minted by the log at emission

    def __post_init__(self):
        object.__setattr__(self, "type", ActionType(self.type))
        if self.spec is not None and not isinstance(
            self.spec, (TradeSpec, StructureSpec)
        ):
            raise TypeError(
                "Action.spec must be a TradeSpec, a StructureSpec, or None"
            )
        if self.size is not None and not isinstance(self.size, (int, float)):
            raise TypeError(
                f"Action.size must be a number or None, got "
                f"{type(self.size).__name__}"
            )
        self._validate_shape()

    # --- shape validation (fail-loud on any unlisted shape) -------------

    def _validate_new(self):
        if self.structure_id is not None:
            # Partial add to an existing structure (delta hedging).
            if self.spec is not None:
                raise ValueError(
                    "a partial-add Action carries no spec; it grows an "
                    "existing structure"
                )
            if self.trade_id is None:
                raise ValueError(
                    "a partial-add Action needs trade_id and structure_id"
                )
            if self.size is None or self.size <= 0:
                raise ValueError(
                    "a partial-add Action needs a positive size"
                )
            return
        if self.size is not None:
            raise ValueError(
                "a NEW Action that creates or extends a trade carries no "
                "size"
            )
        if isinstance(self.spec, TradeSpec):
            if self.trade_id is not None:
                raise ValueError(
                    "a trade-creating Action carries no trade_id"
                )
            if not self.spec.structures:
                raise ValueError(
                    "a trade-creating Action needs at least one structure"
                )
            for structure in self.spec.structures:
                if not structure.legs:
                    raise ValueError(
                        "a trade-creating structure needs at least one leg"
                    )
        elif isinstance(self.spec, StructureSpec):
            if self.trade_id is None:
                raise ValueError(
                    "a trade-extending Action needs a trade_id"
                )
            if not self.spec.legs:
                raise ValueError(
                    "a trade-extending Action needs at least one leg"
                )
        else:
            raise ValueError(
                "a NEW Action needs a TradeSpec (create) or a StructureSpec "
                "(extend)"
            )

    def _validate_unwind(self):
        if self.spec is not None:
            raise ValueError(
                "an UNWIND Action carries no spec; it addresses an "
                "existing scope"
            )
        if self.structure_id is not None and self.trade_id is None:
            raise ValueError(
                "a structure-scoped UNWIND Action needs trade_id and "
                "structure_id"
            )
        if self.size is not None:
            if self.structure_id is None:
                raise ValueError(
                    "an UNWIND size requires a structure_id"
                )
            if self.size <= 0:
                raise ValueError(
                    "an UNWIND size must be a positive amount"
                )

    def _validate_shape(self):
        if self.type is ActionType.NEW:
            self._validate_new()
        else:
            self._validate_unwind()


@dataclass(frozen=True)
class ActionGroup:
    """One strategic decision producing one or more Actions.

    A strategy may emit multiple ActionGroups per loop day — one per decision.
    A group's actions are converted into one ``OrderGroup`` and committed
    atomically in emission order; the tuple shape is the schema's and imposes no
    single-action cap.

    ``action_group_id`` / ``emission_date`` are assigned by the log at emission.
    There is deliberately **no** group-level ``tags``: trade-level tags ride
    :class:`TradeSpec`, and there is no replacement-lineage field (replacement
    belongs to the scaling rule, which is future work).  There is also no
    group-level sizing date: a group may span structures sized on different
    days, so the reference observation rides each :class:`StructureSpec`.

    ``provenance`` is **engine-assigned**, never declared: the log stamps it at
    emission, so the label identifies the emitter rather than what the emitter
    claims.  The value is ``"signal"`` for a signal's own emissions and the
    rule's declared name for a synthesis emission.  Leaving it ``None`` is the
    only legal thing a signal can do; setting it raises.
    """

    provenance: str | None = None
    actions: tuple[Action, ...] = ()
    action_group_id: str | None = None
    emission_date: str | None = None

    def __post_init__(self):
        object.__setattr__(self, "actions", tuple(self.actions or ()))
        if not self.actions:
            raise ValueError("an ActionGroup requires at least one Action")
        if self.provenance is not None:
            raise ValueError(
                "provenance is assigned by the log at emission, not by the signal "
                f"(got {self.provenance!r})"
            )
        for action in self.actions:
            if not isinstance(action, Action):
                raise TypeError(
                    "ActionGroup.actions must hold Action objects"
                )


class ActionGroupRecord:
    """One emitted ActionGroup plus its downstream execution facts.

    The record is created by :meth:`ActionGroupLog.append`, which stamps
    ``action_group_id`` / ``emission_date`` and one ``action_id`` per action.
    ``action_ids`` is therefore **derived** from the actions, never stored
    beside them: there is no parallel array to keep in step.  Its facts --
    ``outcome`` and ``per_action_fill_status`` -- are written exactly once,
    together, by :meth:`finalize`; there is no other mutation path.  The
    record is never removed from the log.

    Write-once is tracked by a private ``_finalized`` flag, never by a data
    field: a fact and a state flag must not share a field.

    ``per_action_fill_status`` is
    ``{action_id: {trade_id: {structure_id: LegFill tuple}}}``: both ids the
    commit minted or addressed sit under the action that produced them, at the
    depth the book has -- action -> trade -> structure.  The innermost level is
    a dict of structures, not one structure: a whole-book ``UNWIND`` closes
    every structure of every trade.  The map is empty for a ``BLOCKED`` group
    (commit never runs for one).  A per-trade view is a function over this log
    (``ActionGroupLog.by_trade``), never a second record type.
    """

    __slots__ = (
        "action_group",
        "_finalized",
        "_outcome",
        "_per_action_fill_status",
    )

    def __init__(self, action_group: ActionGroup):
        for action in action_group.actions:
            if action.action_id is None:
                raise ValueError(
                    f"ActionGroup {action_group.action_group_id!r} carries an "
                    f"unstamped action; ids are minted by "
                    f"ActionGroupLog.append"
                )
        self.action_group = action_group
        self._finalized = False
        self._outcome: ExecutionOutcome | None = None
        self._per_action_fill_status: dict = {}

    @property
    def action_ids(self) -> tuple[str, ...]:
        """The actions' own ids, in emission order (derived, not stored)."""
        return tuple(action.action_id for action in self.action_group.actions)

    @property
    def outcome(self) -> ExecutionOutcome | None:
        return self._outcome

    @property
    def per_action_fill_status(self) -> dict:
        return self._per_action_fill_status

    def finalize(
        self,
        outcome: ExecutionOutcome,
        per_action_fill_status: dict,
    ) -> None:
        """Write the record's facts exactly once, enforcing their invariants.

        A ``FILLED`` record keys ``per_action_fill_status`` by every
        ``action_id``, each value a dict of
        ``trade_id -> {structure_id: fills}``; a ``BLOCKED`` record carries
        ``{}``.  Validation is **shape, not content**: every action id must be
        present and every value must be a dict, so an empty inner dict is a
        legal value -- ``finalize`` does not require the map to describe a
        trade.  Raises ``RuntimeError`` on a second call.  Validation happens
        **before** ``_finalized`` is set, so a failed call leaves the record
        unfinalized and a later valid call succeeds.
        """
        if self._finalized:
            raise RuntimeError("ActionGroupRecord.finalize is write-once")
        if not isinstance(outcome, ExecutionOutcome):
            raise TypeError("outcome must be an ExecutionOutcome")
        if not isinstance(per_action_fill_status, dict):
            raise TypeError("per_action_fill_status must be a dict")
        if outcome is ExecutionOutcome.FILLED:
            if set(per_action_fill_status) != set(self.action_ids):
                raise ValueError(
                    "per_action_fill_status must key every action_id"
                )
            for value in per_action_fill_status.values():
                if not isinstance(value, dict):
                    raise TypeError(
                        "per_action_fill_status values must be dicts"
                    )
        elif per_action_fill_status:
            raise ValueError(
                "a blocked group carries an empty per_action_fill_status"
            )
        self._outcome = outcome
        self._per_action_fill_status = dict(per_action_fill_status)
        self._finalized = True


@dataclass(frozen=True)
class AggregationContext:
    """Everything synthesis and its rules may read for one loop day.

    Frozen: a mutable context handed to every rule would be a cross-rule
    contamination hazard.  ``date`` is the loop day T; ``action_group_log`` is
    the run's log (rules may read any strategy's records), ``position_book``
    the T-1 position snapshot, ``calendar`` the run's provider and ``config``
    the run's :class:`~backtester.engine.config.BacktestConfig`.
    ``execution_log`` is the run's live execution log (``None`` is legal for
    unit stubs that do not exercise execution).
    """

    date: str
    action_group_log: "ActionGroupLog"
    execution_log: "ExecutionGroupLog | None"
    position_book: "PositionBook"
    calendar: "CalendarProvider | None"
    config: "BacktestConfig | None"
