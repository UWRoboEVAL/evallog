"""Map other names of a policy to one standard name."""

from pathlib import Path

import pandas as pd


def read_aliases(path: str | Path) -> dict[str, str]:
    """Read an alias file and return a dict from alias to standard name.

    The file is a CSV with the columns ``alias`` and ``name``.

    Args:
        path: The alias file.

    Returns:
        A dict from each alias to its standard name.

    Raises:
        ValueError: The file is empty, a column is missing, or one alias
            has two names.
    """
    try:
        table = pd.read_csv(path, dtype=str, keep_default_na=False)
    except pd.errors.EmptyDataError:
        raise ValueError(f"The alias file is empty: {path}") from None

    missing = [col for col in ("alias", "name") if col not in table.columns]
    if missing:
        raise ValueError(f"The alias file is missing: {', '.join(missing)}")

    aliases = {}
    for alias, name in zip(table["alias"], table["name"], strict=True):
        if alias in aliases and aliases[alias] != name:
            raise ValueError(
                f"The alias {alias!r} has two names: {aliases[alias]!r} and {name!r}"
            )
        aliases[alias] = name
    return aliases


def apply_aliases(policies: pd.Series, aliases: dict[str, str]) -> pd.Series:
    """Replace each alias with its standard name. Other names stay the same.

    Args:
        policies: The policy names.
        aliases: A dict from alias to standard name, from ``read_aliases``.

    Returns:
        The policy names with each alias replaced. The input is not changed.
    """
    return policies.map(lambda policy: aliases.get(policy, policy))
