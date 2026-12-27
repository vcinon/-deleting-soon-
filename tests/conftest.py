import os
import tempfile

# Set before anything from Triage or Qt is imported, so no test can reach the real settings.
_scratch = tempfile.mkdtemp(prefix="triage-tests-")
for _name in ("XDG_CONFIG_HOME", "XDG_DATA_HOME", "XDG_CACHE_HOME", "XDG_STATE_HOME"):
    os.environ[_name] = os.path.join(_scratch, _name.lower())
os.environ["QT_QPA_PLATFORM"] = "offscreen"
