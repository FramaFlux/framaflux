"""Keep the test suite away from the developer's learned style library.

The style memory lives inside the project (``style/profile.json``) so it can
travel between machines. Tests must never read or modify it: each run points
FramaFlux at an empty temporary library and inbox unless a test overrides them.
"""

import os
import tempfile
from pathlib import Path

_root = Path(tempfile.mkdtemp(prefix="framaflux-tests-style-"))
os.environ["FRAMAFLUX_STYLE_LIBRARY"] = str(_root / "profile.json")
os.environ["FRAMAFLUX_STYLE_INBOX"] = str(_root / "inbox")
