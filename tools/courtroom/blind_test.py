"""Drop-in standalone wrapper for courtroom.blind_test."""

import sys
from pathlib import Path

_SRC = Path(__file__).resolve().parents[2] / "src"
if str(_SRC) not in sys.path:
    sys.path.insert(0, str(_SRC))

from courtroom.blind_test import *  # noqa: E402,F403
from courtroom.blind_test import main  # noqa: E402

if __name__ == "__main__":
    raise SystemExit(main())
