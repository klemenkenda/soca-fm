"""Queries, one function each, grouped by subject. No SQL text lives in ``api/``.

A function takes its values as arguments and passes them as parameters; it never formats them into
the statement. Functions that return data with an access class will take the caller's allowed
classes as a required argument and filter in SQL (plans 08 and 17).
"""
