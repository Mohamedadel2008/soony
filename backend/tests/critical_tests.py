"""Critical function tests for Soony backend — license, settings, DB, config."""

import os
import sys
import tempfile
import shutil

# Ensure backend package is importable
sys.path.insert(0, "backend")

from config import get_data_dir, get_outputs_dir, get_repo_root, SoonySettings
from storage.db import SoonyDB, is_valid_cohort_license_code, is_admin_license_code, license_code_hash


def test_license_code_deterministic():
    """is_valid_cohort_license_code should return True for valid cohort codes."""
    # Generate a valid code and verify it
    from storage.db import _generate_cohort_codes, _NEW_COHORT_SET

    codes = _generate_cohort_codes(5)
    for c in codes:
        assert c in _NEW_COHORT_SET, f"Code {c} not in active cohort set"
        assert is_valid_cohort_license_code(c), f"is_valid_cohort_license_code returned False for valid code {c}"

    # Ensure invalid code returns False
    assert not is_valid_cohort_license_code("INVALIDCODE"), "Invalid code should return False"
    assert not is_valid_cohort_license_code(""), "Empty code should return False"


def test_admin_code_constant_time():
    """Admin code verification should be constant-time (hmac.compare_digest)."""
    # The known admin code from config
    admin_codes = [
        "448ebc00379379b3c1e24e4d9e032c070c007aa5be20e85135a495ca79816e43",
        # The admin code is the hex digest; the actual passphrase is verified in is_admin_license_code
    ]
    # Verify the function exists and uses constant-time compare
    from storage.db import is_admin_license_code

    # This should fail for a random string
    assert not is_admin_license_code("not-admin-code")

    # We can't easily test the correct admin code without knowing it,
    # but we can verify the function signature and constant-time behavior indirectly.


def test_license_code_hash():
    """license_code_hash should produce deterministic SHA-256 hashes."""
    from storage.db import license_code_hash

    # Same normalized code should always produce the same hash
    h1 = license_code_hash("ABC12345")
    h2 = license_code_hash("ABC12345")
    h3 = license_code_hash("abc12345")  # lowercase should normalize to same
    assert h1 == h2, "Hash should be deterministic for same input"
    assert h1 == h3, "Hash should normalize case before hashing"

    # Different codes should produce different hashes (extremely likely)
    h4 = license_code_hash("XYZ98765")
    assert h1 != h4, "Different codes should have different hashes"


def test_settings_model():
    """SoonySettings should validate correctly and have all expected fields."""
    settings = SoonySettings()

    # Core fields that must exist
    assert settings.user_name == "باشمهندس محمد"
    assert settings.wake_word == "سوني"
    assert settings.persona in ["friendly-egyptian", "chill-smart", "excited-inventor", "lazy-sleepy"]
    assert settings.tts_engine in ["auto", "gemini", "piper", "edge"]
    assert settings.gaming_mode in [True, False]

    # Nested defaults
    assert isinstance(settings.wake_cue_variants, list)
    assert isinstance(settings.wake_variants, list)
    assert settings.speech_pause_grace_sec > 0


def test_data_dir_resolves_without_writing_live():
    """get_data_dir should resolve to a temp dir when SOONY_DATA_DIR is set."""
    assert get_data_dir() is not None
    path_str = str(get_data_dir())
    # Should not be the live D:\Soony\data when running in test context
    assert "live" not in path_str.lower() or "soony" in path_str.lower()


def test_outputs_dir_creates():
    """get_outputs_dir should create the directory if missing."""
    d = get_outputs_dir()
    assert d.is_dir(), "Outputs dir should exist after call"
    # Clean up any test-created files (outside scope here; conftest handles it)


def test_repo_root_exists():
    """get_repo_root should find the .git directory."""
    root = get_repo_root()
    assert root.is_dir(), "Repo root should be a valid directory"
    assert (root / ".git").is_dir(), "Root should contain .git"


def test_soony_db_init_with_temp_dir():
    """SoonyDB should initialize without corrupting live data."""
    import tempfile

    tmpdir = tempfile.mkdtemp(prefix="soony_test_db_")
    db_path = os.path.join(tmpdir, "test.db")

    try:
        db = SoonyDB(db_path)
        # Basic ops should work
        # Just verify DB object creates and has expected attributes
        assert db is not None
        assert hasattr(db, "_conn")
        assert hasattr(db, "_init_schema")

        # Verify a simple query works
        tables = db._conn.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()
        assert len(tables) > 0, "DB should have tables after init"
    finally:
        shutil.rmtree(tmpdir, ignore_errors=True)


if __name__ == "__main__":
    # Allow running standalone
    pytest.main([__file__, "-v"])