"""The append-only execution-group log.

One record per **order group**, complete at construction.  The record embeds
the ``OrderGroup`` it is about, so the group, its orders and the fills keyed by
``order_id`` travel as one object; ``ExecutionGroupRecord`` is defined beside
the backend that builds it (:mod:`backtester.pipeline.execution`), not here.

``append`` adds no fact of its own -- no sequence number, no log-side timestamp
-- so it stores the record it was handed: ``append(record) is record``.  The
mappings inside are therefore shared with the caller, not copied; a consumer
must treat them as read-only.  The ``action_group_id <-> order_group_id`` pair
lives on :class:`~backtester.pipeline.order_mapping.OrderMapping`, not here.

``freeze()`` seals the log when a run finishes: appending afterwards raises.
Sealing is idempotent and legal on an empty log, so a cold start may rebuild a
log from restored records and then seal it.
"""

from __future__ import annotations

from backtester.pipeline.execution import ExecutionGroupRecord


class ExecutionGroupLog:
    """Append-only log of execution-group records, indexed by order group."""

    def __init__(self):
        self._records: list[ExecutionGroupRecord] = []
        self._by_group: dict[str, ExecutionGroupRecord] = {}
        self._sealed = False

    @classmethod
    def from_records(cls, records) -> "ExecutionGroupLog":
        """Rebuild an unsealed log from restored records, in order.

        Records are stored as given without copying, without calling this
        log's ``append`` and without finalizing anything.  Raises
        ``TypeError`` for a non-``ExecutionGroupRecord`` item and
        ``ValueError`` for a duplicate ``order_group_id``.
        """
        log = cls()
        for record in records:
            if not isinstance(record, ExecutionGroupRecord):
                raise TypeError(
                    f"ExecutionGroupLog.from_records expects "
                    f"ExecutionGroupRecord items, got "
                    f"{type(record).__name__}"
                )
            order_group_id = record.order_group.order_group_id
            if order_group_id in log._by_group:
                raise ValueError(
                    f"duplicate order_group_id {order_group_id!r} in records"
                )
            log._records.append(record)
            log._by_group[order_group_id] = record
        return log

    def freeze(self) -> None:
        """Seal the log: a finished run's history is read-only."""
        self._sealed = True

    def append(self, record: ExecutionGroupRecord) -> ExecutionGroupRecord:
        """Append *record* and return it -- the same object, not a copy."""
        if self._sealed:
            raise RuntimeError(
                f"{type(self).__name__} is sealed; a run's log is written once"
            )
        if not isinstance(record, ExecutionGroupRecord):
            raise TypeError(
                f"ExecutionGroupLog.append expects an ExecutionGroupRecord, "
                f"got {type(record).__name__}"
            )
        order_group_id = record.order_group.order_group_id
        if order_group_id in self._by_group:
            raise RuntimeError(
                f"duplicate order_group_id {order_group_id!r}: an "
                f"execution group is written once"
            )
        self._records.append(record)
        self._by_group[order_group_id] = record
        return record

    def __len__(self) -> int:
        return len(self._records)

    def __iter__(self):
        return iter(self._records)

    @property
    def records(self) -> tuple[ExecutionGroupRecord, ...]:
        """Every record, in append order (the stored objects, not copies)."""
        return tuple(self._records)

    def record_for_group(
        self, order_group_id: str
    ) -> ExecutionGroupRecord | None:
        """The record for *order_group_id*, or ``None``."""
        return self._by_group.get(order_group_id)
