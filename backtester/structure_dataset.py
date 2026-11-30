"""The report boundary: one report's structure rows, in both currencies.

A report never needs the :class:`~backtester.summary.Summary` that built the
rows, only the rows -- and the two currency views of them.  Handing over a
``StructureDataset`` says nothing about which view a report reads: every report
reads ``base`` by default, and the one report that renders both (see
``by_underlying``) reads ``local`` / ``base`` explicitly.
"""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class StructureDataset:
    """One report's structure rows, in both currency views.

    ``base`` is the converted view every report reads by default.  ``local``
    holds the same structures in their own currency and exists for
    ``by_underlying``, the only report that renders both at once.
    """

    local: list[dict]
    base: list[dict]
