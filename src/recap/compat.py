"""Files written before 5.10 named the per-nucleus ICP8 call "infected" / "VRC+" (since 5.10: ICP8+;
VRC+ now means the nucleus holds a replication compartment). They are read under the names used now.
"""

from __future__ import annotations

from typing import Any

import pandas as pd

OLD_NAMES = {
    "infected": "icp8_pos",
    "vrc_pos": "icp8_pos",
    "vrc_neg": "icp8_neg",
    "vrc_call": "icp8_call",
    "vrc_marked": "icp8_marked",
    "n_infected": "n_icp8_pos",
    "n_uninfected": "n_icp8_neg",
    "pct_infected": "pct_icp8_pos",
    "pct_vrc_pos": "pct_icp8_pos",
    "n_infected_low": "n_icp8_pos_low",
    "n_infected_high": "n_icp8_pos_high",
    "vrc_area_fraction": "icp8_area_fraction",
    "vrc_integrated": "icp8_integrated",
    "manual_infected": "manual_icp8_pos",
    "manual_uninfected": "manual_icp8_neg",
    "program_infected": "program_icp8_pos",
    "program_uninfected": "program_icp8_neg",
    "manual_pct_infected": "manual_pct_icp8_pos",
    "program_pct_infected": "program_pct_icp8_pos",
    "both_infected": "both_icp8_pos",
    "both_uninfected": "both_icp8_neg",
}


def modern(df: pd.DataFrame) -> pd.DataFrame:
    """A table with its columns under today's names (an old name is kept if the new one is there too)."""
    names = {old: new for old, new in OLD_NAMES.items() if old in df.columns and new not in df.columns}
    return df.rename(columns=names) if names else df


def read_table(path, **kw) -> pd.DataFrame:
    """pd.read_csv for a table recap wrote (per-nucleus, per-image, comparison, manual counts), of any version."""
    return modern(pd.read_csv(path, **kw))


def modern_keys(d: dict[str, Any]) -> dict[str, Any]:
    """A record (a run log's image entry, a saved result's numbers) with its keys under today's names."""
    return {(OLD_NAMES.get(k, k) if OLD_NAMES.get(k, k) not in d else k): v for k, v in d.items()}
