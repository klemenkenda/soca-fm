"""Which series are good enough to train a forecasting model with, and what goes beside them (D-207, plan 19 part A).

One definition for the weekly judgement, the dashboard and the export: ``configs/corpus/v1.yaml``. ``judge`` looks at
the values of one series, ``sets`` at all of them together, ``context`` at what may stand beside a target; ``count``
does it for the store, ``view`` answers the page and ``export`` writes the files.
"""

from .view import Choice, NotYet, as_card, as_csv, context_page, proposal, series

__all__ = ["Choice", "NotYet", "as_card", "as_csv", "context_page", "proposal", "series"]
