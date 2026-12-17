"""Keep the numbers in a LaTeX paper tied to the result files they came from."""

__version__ = "0.1.0"

from .check import Result, run_check  # noqa: E402
from .naming import macro_name  # noqa: E402
from .record import Number, NumberSet, load, record, recorded, write  # noqa: E402

__all__ = [
    "Number",
    "NumberSet",
    "Result",
    "load",
    "macro_name",
    "record",
    "recorded",
    "run_check",
    "write",
    "__version__",
]
