from __future__ import annotations

from abc import ABC, abstractmethod
from typing import TYPE_CHECKING

import pandas as pd

if TYPE_CHECKING:
    from backtester.analysis.structure_dataset import StructureDataset
    from backtester.analysis.summary import Summary


class BaseReport(ABC):
    requires_local_currency: bool = False

    @abstractmethod
    def build(
        self,
        summary: Summary,
        trades: list,
        dataset: StructureDataset,
        report_config: dict,
        output_name: str,
        fx_series: dict | None,
    ) -> dict[str, pd.DataFrame]:
        """Render this report's frames from *dataset*.

        ``dataset`` is the report boundary and carries the structure rows in
        both currency views.  A report reads ``dataset.base``, the converted
        view; the one report that renders both (``by_underlying``) reads
        ``dataset.local`` and ``dataset.base``.  ``fx_series`` is the aligned
        factor cache, handed to a local-currency report and ``None`` to a base
        one.
        """
        ...
