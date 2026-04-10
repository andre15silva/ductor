"""Tests for Matrix media download using sys.modules injection for nio.

``download_matrix_media`` imports ``nio.DownloadError`` lazily inside the
function body. Using ``patch("nio.DownloadError", ...)`` only works if nio
is already in sys.modules *and* the attribute reference in the production
code is resolved from sys.modules at call time. These tests inject a full
nio stub to guarantee the correct class identity for isinstance() checks.
"""
from __future__ import annotations

import sys
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock, patch


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _make_nio_stub():
    """Minimal nio stub with DownloadError that survives isinstance() checks."""
    stub = MagicMock(name="nio")
    # DownloadError must be a real class (not a MagicMock) for isinstance to work
    stub.DownloadError = type("DownloadError", (), {"message": "error"})
    return stub


def _make_event(mxc_url="mxc://server/abc", body="file.pdf", msgtype="m.file", mime="application/pdf"):
    event = MagicMock()
    event.url = mxc_url
    event.body = body
    event.source = {"content": {"info": {"mimetype": mime}, "msgtype": msgtype}}
    return event


# ---------------------------------------------------------------------------
# Tests
# ---------------------------------------------------------------------------

class TestDownloadErrorSysModulesInjection:
    """DownloadError isinstance check requires sys.modules class identity."""

    async def test_download_error_returns_none_via_sys_modules(self, tmp_path: Path) -> None:
        """When the download response IS a DownloadError subclass, return None."""
        nio_stub = _make_nio_stub()
        client = AsyncMock()

        # Return an *instance* of the same DownloadError class that's in sys.modules
        error_instance = nio_stub.DownloadError()
        error_instance.message = "404 Not Found"
        client.download.return_value = error_instance

        with patch.dict(sys.modules, {"nio": nio_stub}):
            import importlib
            import ductor_bot.messenger.matrix.media as mod
            importlib.reload(mod)

            result = await mod.download_matrix_media(client, _make_event(), tmp_path)

        assert result is None

    async def test_non_download_error_proceeds_to_write(self, tmp_path: Path) -> None:
        """A successful (non-DownloadError) response proceeds to write the file."""
        nio_stub = _make_nio_stub()
        client = AsyncMock()

        # Return something that is NOT a DownloadError
        success_resp = MagicMock(spec=[])  # no attributes → not a DownloadError
        client.download.return_value = success_resp

        dest_path = tmp_path / "file.pdf"

        with patch.dict(sys.modules, {"nio": nio_stub}):
            import importlib
            import ductor_bot.messenger.matrix.media as mod
            importlib.reload(mod)

            with patch.object(mod, "_prepare_destination", return_value=dest_path), \
                 patch.object(mod, "process_image", return_value=dest_path), \
                 patch.object(mod, "_update_index"):
                result = await mod.download_matrix_media(client, _make_event(), tmp_path)

        assert result is not None
        assert result.file_name == "file.pdf"

    async def test_no_mxc_url_returns_none_without_calling_download(self, tmp_path: Path) -> None:
        """Events without a URL must not trigger a download call."""
        nio_stub = _make_nio_stub()
        client = AsyncMock()

        event = MagicMock()
        event.url = None

        with patch.dict(sys.modules, {"nio": nio_stub}):
            import importlib
            import ductor_bot.messenger.matrix.media as mod
            importlib.reload(mod)

            result = await mod.download_matrix_media(client, event, tmp_path)

        assert result is None
        client.download.assert_not_awaited()


class TestNioImportMissing:
    """If nio is not importable, download_matrix_media must surface the error."""

    async def test_import_error_propagates(self, tmp_path: Path) -> None:
        with patch.dict(sys.modules, {"nio": None}):
            import importlib
            import ductor_bot.messenger.matrix.media as mod
            importlib.reload(mod)

            client = AsyncMock()

            import pytest
            with pytest.raises((ImportError, TypeError)):
                await mod.download_matrix_media(client, _make_event(), tmp_path)
