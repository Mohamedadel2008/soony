from __future__ import annotations

import atexit
import os
import shutil
import tempfile

# Guarantee test runs NEVER touch the user's live D:\Soony\data (settings.json / soony.db)
_PYTEST_DATA_DIR = tempfile.mkdtemp(prefix="soony_pytest_data_")
os.environ["SOONY_DATA_DIR"] = _PYTEST_DATA_DIR
atexit.register(lambda: shutil.rmtree(_PYTEST_DATA_DIR, ignore_errors=True))
