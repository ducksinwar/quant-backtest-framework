from __future__ import annotations

from abc import ABC, abstractmethod
from typing import TYPE_CHECKING

import pandas as pd

from backtester.analysis.reports._schema import ConfigValue

if TYPE_CHECKING:
    from backtester.analysis.structure_dataset import StructureDataset
    from backtester.analysis.summary import Summary


class BaseReport(ABC):
    @abstractmethod
    def build(
        self,
        summary: Summary,
        trades: list,
        dataset: StructureDataset,
        report_config: dict,
        output_name: str,
    ) -> dict[str, pd.DataFrame]:
        """Render this report's frames from *dataset*.

        ``dataset`` is the report boundary: it carries the structure data in
        both currency views plus, when applicable, the one ``FxFactor`` those
        ``base`` dicts were converted with.  A report reads what it needs and
        ignores the rest -- ``dataset.base`` is the converted view,
        ``by_underlying`` is the one report that also reads ``dataset.local``,
        and ``dataset.fx`` is ``None`` wherever no conversion happened.

        ``report_config`` arrives validated by
        ``backtester.analysis.spec_validation``: a report reads the keys its
        ``config_schema`` declares and assumes their types.  It must not
        re-validate them.  ``build`` is called by ``Summary``, and by
        ``ByUnderlyingReport`` for its sub-reports; it is never called by users,
        assumes a validated config, and is not a supported entry point.
        """
        ...

    #: Every config key this report reads and the validator its value must
    #: satisfy.  Rebind on a subclass, never mutate: the base mapping is shared
    #: by every report.  The empty default rejects every key, so a report that
    #: reads a config must declare it and forgetting to is loud rather than
    #: silent.
    config_schema: dict[str, ConfigValue] = {}
