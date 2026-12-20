"""Rules, alerts and data-quality watchdogs (plan 11).

    table      rules.csv, the reviewable list of rules, and its copy in the table ``rule``
    evaluate   what the values of a series say about a rule; no database
    alerts     alerts with a beginning and an end, written once
    engine     the pass over what changed, and the service that repeats it

A rule is evaluated when values arrive, not when somebody opens a page. Alerts are of three classes
(``system``, ``data``, ``hazard``) and three levels (``info``, ``warning``, ``alarm``).
"""
