"""Queries, one function each, grouped by subject. No SQL text lives in ``api/``.

A function takes its values as arguments and passes them as parameters; it never formats them into
the statement. Functions that return data with an access class take the caller's ``Access`` as a
required argument and put its condition into the SQL (plans 08 and 17; ``access.py``).

    system    what the database is; the loader's state; who to credit
    registry  sources, quantities, entities, relations, series
    latest    the newest value of a quantity at every entity
    events    what happened: accidents, interventions, earthquakes, road events, outages
    alerts    what the rules opened (plan 11)
"""
