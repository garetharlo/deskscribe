import uuid

import pytest


@pytest.fixture(autouse=True)
def _no_real_remembered_folder(tmp_path_factory, monkeypatch):
    """No test may read or write the user's own folder of remembered files."""
    monkeypatch.setenv("DESKSCRIBE_REMEMBER", str(tmp_path_factory.getbasetemp() / f"remembered-{uuid.uuid4().hex}"))
