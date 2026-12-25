"""Environment for an isolated product Python child process."""

import os
from pathlib import Path


def product_environment(solver_python: Path, mpl_cache: Path) -> dict[str, str]:
    environment = os.environ.copy()
    environment.update(PYTHONUNBUFFERED="1", PYTHONIOENCODING="utf-8", MPLBACKEND="Agg",
                       MPLCONFIGDIR=str(mpl_cache), PYTHONDONTWRITEBYTECODE="1")
    environment["PATH"] = str(solver_python.parent) + os.pathsep + environment.get("PATH", "")
    environment.pop("PYTHONPATH", None)
    # The Windows stdio launcher forwards SYSTEMROOT but may omit WINDIR.
    if os.name == "nt" and environment.get("SYSTEMROOT"):
        environment.setdefault("WINDIR", environment["SYSTEMROOT"])
    return environment
