"""Reading the dashboard's own cache files without running anything (plan 17 step 23).

``pickle.loads`` calls whatever the file names, which can be any function: a changed file in
``data/`` would run code in the web process. The two caches of the dashboard hold numbers, text,
lists, tuples, dictionaries, sets and times. ``loads`` lets a file name only the few constructors
those values need, so such a file can no longer do more than be wrong.
"""

from __future__ import annotations

import importlib
import io
import pickle
from typing import Any

# (module, name) a cache file may name: constructors of values, nothing that acts
ALLOWED = frozenset(
    {
        ("builtins", "frozenset"),
        ("builtins", "set"),
        ("datetime", "datetime"),
        ("datetime", "timedelta"),
        ("datetime", "timezone"),
        ("pandas._libs.tslibs.timestamps", "_unpickle_timestamp"),
        ("pandas._libs.tslibs.timestamps", "Timestamp"),
        ("pandas._libs.tslibs.nattype", "_nat_unpickle"),
        ("pandas._libs.tslibs.nattype", "__nat_unpickle"),
        ("pytz", "_UTC"),
    }
)


class _Plain(pickle.Unpickler):
    def find_class(self, module: str, name: str) -> Any:
        if (module, name) not in ALLOWED:
            raise pickle.UnpicklingError(f"a cache file names {module}.{name}: only plain data is read")
        return getattr(importlib.import_module(module), name)


def loads(data: bytes) -> Any:
    return _Plain(io.BytesIO(data)).load()
