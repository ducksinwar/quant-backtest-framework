"""Report-spec validation: a mistyped spec fails at construction, not silently.

The engine refuses bad input loudly at every stage; the analysis layer used to
be the exception.  A misspelled report name reached
``Summary._generate_report_tree``, missed ``REPORTS`` and returned quietly, so a
run came back with a shorter workbook and no error.  :func:`validate_spec` walks
the same tree the generator walks and raises ``ValueError`` naming the offending
key and the valid alternatives, so no report can be silently absent.

What is checked (and nothing else -- a per-report key this module does not know
about is left to the report):

* every leaf key names a report in :data:`REPORTS`, unless the value is a group
  (a dict carrying ``"reports"``);
* a group's ``"reports"`` value is a dict, and a group carries nothing else:
  it takes exactly ``"filter"`` and ``"reports"``;
* ``"filter"`` is legal at any level, root or group, and must be callable.  On
  a group it is **required**: a group exists to scope a filter, and one without
  a filter would repeat its parent's reports under a new name;
* a report's config is ``True`` or a dict -- ``None`` is not a second way to
  say "off", because a key that is written is read;
* every config key must be one the report's ``config_schema`` declares, and its
  value must satisfy that key's validator; a value whose validator yields
  children is validated recursively as the report each child names, and a
  repeat on the branch raises.

Unknown keys are reported before value errors, and among value errors the first
key in the author's write order wins -- there is no fixed sequence.

Consequence of validating at construction: a report registered into
``REPORTS`` *after* a ``Summary`` is built cannot be used by that instance --
the spec was already checked against the registry as it stood.  Registering
before constructing works, and that is the supported order.
"""

from __future__ import annotations

from backtester.analysis.reports._registry import REPORTS


def validate_spec(reports_spec: dict) -> None:
    """Validate a ``Summary`` spec's ``reports`` tree in place.

    Raises ``ValueError`` for an unknown report name, an unknown config key, a
    value the key's validator rejects or a non-callable ``filter``, and
    ``TypeError`` for a config that is neither ``True`` nor a dict.
    """
    if not isinstance(reports_spec, dict):
        raise TypeError(
            f"the summary spec's 'reports' must be a dict, got "
            f"{type(reports_spec).__name__}"
        )
    _validate_tree(reports_spec, ())


def _where(path: tuple[str, ...]) -> str:
    return ".".join(path) if path else "<root>"


def _validate_tree(node: dict, path: tuple[str, ...]) -> None:
    for key, value in node.items():
        if key == "filter":
            _validate_filter(value, path)
            continue
        if isinstance(value, dict) and "reports" in value:
            if "filter" not in value:
                raise ValueError(
                    f"{_where(path + (key,))}: a report group requires a "
                    f"'filter'; without one it would repeat its parent's "
                    f"reports under a new name"
                )
            unknown = set(value) - {"filter", "reports"}
            if unknown:
                raise ValueError(
                    f"{_where(path + (key,))}: unknown report-group key(s) "
                    f"{sorted(unknown)}; a group takes 'filter' and 'reports'"
                )
            _validate_filter(value["filter"], path + (key,))
            nested = value["reports"]
            if not isinstance(nested, dict):
                raise TypeError(
                    f"{_where(path + (key,))}: a report group's 'reports' must "
                    f"be a dict, got {type(nested).__name__}"
                )
            _validate_tree(nested, path + (key,))
            continue
        if key not in REPORTS:
            raise ValueError(
                f"unknown report {key!r} at {_where(path)}; valid reports are "
                f"{sorted(REPORTS)}"
            )
        # A group resets the chain, so a leaf is always the first report on
        # its branch.
        _validate_report(key, value, path + (key,))


def _validate_filter(value, path: tuple[str, ...]) -> None:
    if not callable(value):
        raise ValueError(
            f"{_where(path)}: 'filter' must be callable, got "
            f"{type(value).__name__}"
        )


def _validate_report(
    name: str, config, path: tuple[str, ...], chain: tuple[str, ...] = (),
) -> None:
    """Validate one report's config against the schema its class declares.

    Unknown keys are reported before any value error: a key the report does not
    read makes every value under it moot.  Among value errors, the first key in
    the author's write order wins -- there is no fixed sequence any more.

    ``chain`` holds the reports already being validated on this branch.  It is
    not ``path``: ``path`` also carries group keys, so a group named after a
    report would trip a cycle check against it.
    """
    if config is True:
        return
    if not isinstance(config, dict):
        raise TypeError(
            f"{_where(path)}: a report config must be True or a dict of "
            f"options, got {type(config).__name__} ({config!r}); to omit a "
            f"report, leave its key out"
        )
    schema = REPORTS[name].config_schema
    unknown = set(config) - set(schema)
    if unknown:
        raise ValueError(
            f"{_where(path)}: unknown config key(s) {sorted(unknown)} for "
            f"{name!r}; valid keys are {sorted(schema)}"
        )
    where = _where(path)
    for key, value in config.items():
        validator = schema[key]
        validator.check(name, key, value, where)
        for sub_name, sub_config in validator.children(value):
            if sub_name not in REPORTS or sub_name == name:
                raise ValueError(
                    f"{name}.{key} names unknown report {sub_name!r} at "
                    f"{_where(path + (sub_name,))}; valid reports are "
                    f"{sorted(set(REPORTS) - {name})}"
                )
            if sub_name in chain:
                raise ValueError(
                    f"{name}.{key} at {where} forms a cycle: "
                    f"{' -> '.join(chain + (name, sub_name))}"
                )
            _validate_report(
                sub_name, sub_config, path + (sub_name,), chain + (name,)
            )
