class Trade:
    def __init__(
        self,
        trade_id: str,
        tags: list[str] | None = None,
    ):
        self.trade_id = trade_id
        self.tags = tags
        self.active_structures: list = []
        self.structure_history: list = []
        self.entry_date: str | None = None
        self.exit_date: str | None = None

    def add_structure(self, structure, date: str):
        if self.entry_date is None:
            self.entry_date = date
        self.active_structures.append(structure)
        self.structure_history.append(structure)
        structure.open(date)

    def apply_deltas(self, structure, date: str, leg_deltas) -> None:
        structure.apply_deltas(leg_deltas)
        if structure.is_flat:
            self._remove_from_active(structure)
            if not self.active_structures:
                self.exit_date = date

    def _remove_from_active(self, structure):
        # Slice assignment, not rebinding: another holder of the list (an
        # iterator, a book snapshot, a caller's reference) keeps seeing this
        # one list and its current contents.
        self.active_structures[:] = [
            s for s in self.active_structures if s is not structure
        ]

    def __repr__(self) -> str:
        return f"Trade(id={self.trade_id!r}, entry={self.entry_date!r})"
