"""dpspec: lint, test, and translate data product specifications."""

from importlib.metadata import PackageNotFoundError, version

try:
    __version__ = version("dpspec")
except PackageNotFoundError:  # pragma: no cover - running from a source tree
    __version__ = "0.0.0"

__all__ = ["__version__"]
