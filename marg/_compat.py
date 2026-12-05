"""Backward compatibility with this project's former name, ``marga``.

The package was renamed ``marga`` -> ``marg``. Deployments configured with the
old names keep working: ``MARGA_*`` environment variables, the
``X-Marga-Context`` request header, the ``marga`` vault context and the
``marga`` console command are all still honoured, with a deprecation warning
where one can be raised.
"""

from __future__ import annotations

import os
import warnings
from collections.abc import MutableMapping

LEGACY_ENV_PREFIX = "MARGA_"
ENV_PREFIX = "MARG_"
LEGACY_CONTEXT_HEADER = "x-marga-context"
LEGACY_VAULT_CONTEXT = "marga"


def adopt_legacy_env(environ: MutableMapping[str, str] | None = None) -> list[str]:
    """Copy ``MARGA_*`` variables to their ``MARG_*`` names when those are unset.

    A ``MARG_*`` variable that is already set always wins over its legacy twin.

    Args:
        environ: Mapping to update in place. Defaults to ``os.environ``.

    Returns:
        Sorted legacy variable names whose values were adopted.
    """
    env = os.environ if environ is None else environ
    adopted: list[str] = []
    for name in [key for key in env if key.startswith(LEGACY_ENV_PREFIX)]:
        new_name = ENV_PREFIX + name[len(LEGACY_ENV_PREFIX) :]
        if new_name not in env:
            env[new_name] = env[name]
            adopted.append(name)
    adopted.sort()
    if adopted:
        warnings.warn(
            "MARGA_* environment variables are deprecated; rename them to MARG_*: "
            + ", ".join(adopted),
            DeprecationWarning,
            stacklevel=2,
        )
    return adopted
