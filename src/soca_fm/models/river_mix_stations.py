"""``river_mix`` with the rain that ARSO's stations measured (plan 21; D-173): on trial, shown nowhere.

The same mixture, with another net and other inputs for it: behind the issue time the rain of the stations in
place of ECMWF's, for the simulated flow as for the net (``forecast/station_rain.py``). Chronos-2 is given
what it always was.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from .river_mix import RiverMix

FILE = "river_net_stations.npz"


class RiverMixStations(RiverMix):
    name = "river_mix_stations"
    on = "chronos2_runoff"  # whose stored forecast it moves while it is on trial (forecast/trial.py)
    stations = True  # run.py reads the stations for the models that say so
    suffix = "_stations"

    def fitted(self) -> Any:
        from soca_fm.forecast import river_net

        return self._net or river_net.net(Path(river_net.__file__).with_name(FILE))


def make(**params: Any) -> RiverMixStations:
    return RiverMixStations(**params)
