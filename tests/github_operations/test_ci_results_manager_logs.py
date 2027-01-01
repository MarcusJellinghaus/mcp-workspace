"""Tests for CIResultsManager log retrieval methods."""

import io
import zipfile
from datetime import UTC, datetime
from pathlib import Path
from unittest.mock import Mock, patch

import pytest
import requests

from mcp_workspace.github_operations import CIResultsManager, get_rate_limit_status
from mcp_workspace.traffic_log import make_token_id


class TestDownloadAndExtractZip:
    """Test the _download_and_extract_zip helper method."""

    @pytest.fixture
    def ci_manager(self) -> CIResultsManager:
        """CIResultsManager instance for testing."""
        repo_url = "https://github.com/test/repo.git"

        with patch(
            "mcp_workspace.github_operations.base_manager.get_github_token",
            return_value="test_token",
        ):
            with patch("github.Github"):
                return CIResultsManager(repo_url=repo_url)

    @patch("requests.get")
    def test_successful_download(
        self, mock_requests: Mock, ci_manager: CIResultsManager
    ) -> None:
        """Test successful ZIP download and extraction."""
        # Create a mock ZIP file with test content
        zip_buffer = io.BytesIO()
        with zipfile.ZipFile(zip_buffer, "w") as zip_file:
            zip_file.writestr("test/1_Setup.txt", "Setting up test environment...")
            zip_file.writestr(
                "test/2_Run tests.txt", "Running tests...\nTest failed: assertion error"
            )
            zip_file.writestr("build/1_Setup.txt", "Setting up build environment...")

        zip_buffer.seek(0)

        # Mock HTTP response
        mock_response = Mock()
        mock_response.content = zip_buffer.getvalue()
        mock_response.raise_for_status = Mock()
        mock_response.history = []
        mock_requests.return_value = mock_response

        # Test the method
        result = ci_manager._download_and_extract_zip(
            "https://api.github.com/repos/test/repo/actions/runs/123/logs"
        )

        # Verify the result
        expected = {
            "test/1_Setup.txt": "Setting up test environment...",
            "test/2_Run tests.txt": "Running tests...\nTest failed: assertion error",
            "build/1_Setup.txt": "Setting up build environment...",
        }
        assert result == expected

        # Verify HTTP request was made correctly
        mock_requests.assert_called_once_with(
            "https://api.github.com/repos/test/repo/actions/runs/123/logs",
            headers={
                "Authorization": "Bearer test_token",
                "Accept": "application/vnd.github.v3+json",
            },
            allow_redirects=True,
            timeout=(10, 60),
        )
        mock_response.raise_for_status.assert_called_once()

    @patch("requests.get")
    def test_http_error(
        self, mock_requests: Mock, ci_manager: CIResultsManager
    ) -> None:
        """Test handling of HTTP errors during download."""
        # Mock HTTP error
        mock_requests.side_effect = requests.exceptions.RequestException(
            "Network error"
        )

        # Test the method - should return empty dict on error
        result = ci_manager._download_and_extract_zip(
            "https://api.github.com/repos/test/repo/actions/runs/123/logs"
        )

        assert result == {}

        mock_requests.assert_called_once()

    @patch("requests.get")
    def test_invalid_zip(
        self, mock_requests: Mock, ci_manager: CIResultsManager
    ) -> None:
        """Test handling of invalid ZIP content."""
        # Mock HTTP response with invalid ZIP content
        mock_response = Mock()
        mock_response.content = b"This is not a valid ZIP file"
        mock_response.raise_for_status = Mock()
        mock_response.history = []
        mock_requests.return_value = mock_response

        # Test the method - should return empty dict on ZIP error
        result = ci_manager._download_and_extract_zip(
            "https://api.github.com/repos/test/repo/actions/runs/123/logs"
        )

        assert result == {}

        mock_requests.assert_called_once()
        mock_response.raise_for_status.assert_called_once()


class TestDownloadTrafficLog:
    """Test traffic-log lines written by _download_and_extract_zip."""

    URL = "https://api.github.com/repos/test/repo/actions/runs/123/logs"

    @pytest.fixture
    def ci_manager(self) -> CIResultsManager:
        """CIResultsManager instance for testing."""
        with patch(
            "mcp_workspace.github_operations.base_manager.get_github_token",
            return_value="test_token",
        ):
            with patch("github.Github"):
                return CIResultsManager(repo_url="https://github.com/test/repo.git")

    @pytest.fixture
    def log_dir(self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
        """Turn the traffic log on, writing into ``tmp_path``."""
        monkeypatch.setattr(
            "mcp_workspace.config.get_traffic_log_dir", lambda: tmp_path
        )
        return tmp_path

    @staticmethod
    def _lines(directory: Path) -> list[str]:
        files = list(directory.glob("github_requests_*.log"))
        assert len(files) == 1
        return files[0].read_text(encoding="utf-8").splitlines()

    @patch("mcp_workspace.github_operations.ci_results_manager.requests.get")
    def test_success_uses_first_hop_rate_limit(
        self, mock_get: Mock, ci_manager: CIResultsManager, log_dir: Path
    ) -> None:
        """A redirected download logs the final status with the API hop's headers."""
        zip_buffer = io.BytesIO()
        with zipfile.ZipFile(zip_buffer, "w") as zip_file:
            zip_file.writestr("result.txt", "ok")
        redirect = Mock()
        redirect.headers = {
            "X-RateLimit-Resource": "core",
            "X-RateLimit-Remaining": "4100",
        }
        mock_response = Mock()
        mock_response.content = zip_buffer.getvalue()
        mock_response.status_code = 200
        mock_response.headers = {}
        mock_response.history = [redirect]
        mock_get.return_value = mock_response

        result = ci_manager._download_and_extract_zip(self.URL)

        assert result == {"result.txt": "ok"}
        lines = self._lines(log_dir)
        assert len(lines) == 1
        assert (
            "GET /repos/test/repo/actions/runs/123/logs | 200 | core 4100" in (lines[0])
        )
        assert "CIResultsManager._download_and_extract_zip" in lines[0]
        assert lines[0].split(" | ")[12] == str(len(zip_buffer.getvalue()))

    @patch("mcp_workspace.github_operations.ci_results_manager.requests.get")
    def test_request_exception_logs_err_line(
        self, mock_get: Mock, ci_manager: CIResultsManager, log_dir: Path
    ) -> None:
        """A raising requests.get logs one ERR line and still returns {}."""
        mock_get.side_effect = requests.exceptions.ReadTimeout("slow")

        result = ci_manager._download_and_extract_zip(self.URL)

        assert result == {}
        lines = self._lines(log_dir)
        assert len(lines) == 1
        assert " | ERR ReadTimeout | " in lines[0]

    @patch("mcp_workspace.github_operations.ci_results_manager.requests.get")
    def test_line_has_token_id(
        self, mock_get: Mock, ci_manager: CIResultsManager, log_dir: Path
    ) -> None:
        """The download line carries the manager token's ID, never the token."""
        mock_get.side_effect = requests.exceptions.ReadTimeout("slow")

        ci_manager._download_and_extract_zip(self.URL)

        lines = self._lines(log_dir)
        assert lines[0].split(" | ")[3] == make_token_id("test_token")
        assert "test_token" not in lines[0]

    @patch("mcp_workspace.github_operations.ci_results_manager.requests.get")
    def test_http_404_logs_status(
        self, mock_get: Mock, ci_manager: CIResultsManager, log_dir: Path
    ) -> None:
        """A 404 response logs one line with status 404 and returns {}."""
        mock_response = Mock()
        mock_response.status_code = 404
        mock_response.content = b'{"message": "Not Found"}'
        mock_response.headers = {}
        mock_response.history = []
        mock_response.raise_for_status.side_effect = requests.exceptions.HTTPError(
            "404 Not Found"
        )
        mock_get.return_value = mock_response

        result = ci_manager._download_and_extract_zip(self.URL)

        assert result == {}
        lines = self._lines(log_dir)
        assert len(lines) == 1
        assert "GET /repos/test/repo/actions/runs/123/logs | 404 | - - | " in lines[0]
        assert lines[0].split(" | ")[12] == str(len(mock_response.content))

    @patch("mcp_workspace.github_operations.ci_results_manager.requests.get")
    def test_log_off_writes_no_file(
        self, mock_get: Mock, ci_manager: CIResultsManager, tmp_path: Path
    ) -> None:
        """With the log off (fixture default) no file is written."""
        mock_get.side_effect = requests.exceptions.ReadTimeout("slow")

        assert ci_manager._download_and_extract_zip(self.URL) == {}
        assert not list(tmp_path.glob("github_requests_*.log"))


class TestDownloadRateLimit:
    """Test rate-limit recording by _download_and_extract_zip."""

    URL = "https://api.github.com/repos/test/repo/actions/runs/123/logs"
    RESET = 1_800_000_000

    @pytest.fixture
    def ci_manager(self) -> CIResultsManager:
        """CIResultsManager instance for testing."""
        with patch(
            "mcp_workspace.github_operations.base_manager.get_github_token",
            return_value="test_token",
        ):
            with patch("github.Github"):
                return CIResultsManager(repo_url="https://github.com/test/repo.git")

    @classmethod
    def _rate_headers(cls, remaining: int) -> dict[str, str]:
        return {
            "X-RateLimit-Resource": "core",
            "X-RateLimit-Limit": "5000",
            "X-RateLimit-Remaining": str(remaining),
            "X-RateLimit-Used": str(5000 - remaining),
            "X-RateLimit-Reset": str(cls.RESET),
        }

    @staticmethod
    def _zip_bytes() -> bytes:
        zip_buffer = io.BytesIO()
        with zipfile.ZipFile(zip_buffer, "w") as zip_file:
            zip_file.writestr("result.txt", "ok")
        return zip_buffer.getvalue()

    @patch("mcp_workspace.github_operations.ci_results_manager.requests.get")
    def test_records_response_headers_without_history(
        self, mock_get: Mock, ci_manager: CIResultsManager
    ) -> None:
        """Rate-limit headers of a direct response are recorded for its host."""
        mock_response = Mock()
        mock_response.content = self._zip_bytes()
        mock_response.status_code = 200
        mock_response.headers = self._rate_headers(4100)
        mock_response.history = []
        mock_get.return_value = mock_response

        assert ci_manager._download_and_extract_zip(self.URL) == {"result.txt": "ok"}

        status = get_rate_limit_status()["core"]
        assert status.limit == 5000
        assert status.remaining == 4100
        assert status.used == 900
        assert status.reset_at == datetime.fromtimestamp(self.RESET, UTC)

    @patch("mcp_workspace.github_operations.ci_results_manager.requests.get")
    def test_records_first_hop_headers_after_redirect(
        self, mock_get: Mock, ci_manager: CIResultsManager
    ) -> None:
        """With a redirect, the API hop's headers are recorded, not the blob's."""
        redirect = Mock()
        redirect.headers = self._rate_headers(4100)
        mock_response = Mock()
        mock_response.content = self._zip_bytes()
        mock_response.status_code = 200
        mock_response.headers = self._rate_headers(1)
        mock_response.history = [redirect]
        mock_get.return_value = mock_response

        assert ci_manager._download_and_extract_zip(self.URL) == {"result.txt": "ok"}

        assert get_rate_limit_status()["core"].remaining == 4100

    @patch("mcp_workspace.github_operations.ci_results_manager.requests.get")
    def test_records_before_raise_for_status(
        self, mock_get: Mock, ci_manager: CIResultsManager
    ) -> None:
        """A 403 with rate-limit headers is still recorded."""
        mock_response = Mock()
        mock_response.status_code = 403
        mock_response.headers = self._rate_headers(0)
        mock_response.history = []
        mock_response.raise_for_status.side_effect = requests.exceptions.HTTPError(
            "403 Forbidden"
        )
        mock_get.return_value = mock_response

        assert ci_manager._download_and_extract_zip(self.URL) == {}

        assert get_rate_limit_status()["core"].remaining == 0

    @patch("mcp_workspace.github_operations.ci_results_manager.requests.get")
    def test_mock_headers_do_not_raise(
        self, mock_get: Mock, ci_manager: CIResultsManager
    ) -> None:
        """Headers that are a bare Mock are ignored without breaking the download."""
        mock_response = Mock()
        mock_response.content = self._zip_bytes()
        mock_response.history = []
        mock_get.return_value = mock_response

        assert ci_manager._download_and_extract_zip(self.URL) == {"result.txt": "ok"}
        assert not get_rate_limit_status()


class TestGetRunLogs:
    """Test the get_run_logs method."""

    @patch("mcp_workspace.github_operations.ci_results_manager.requests.get")
    def test_successful_logs_retrieval(
        self, mock_requests: Mock, mock_repo: Mock, ci_manager: CIResultsManager
    ) -> None:
        """Test successful retrieval of workflow run logs."""
        # Mock workflow run
        mock_run = Mock()
        mock_run.id = 123456789
        mock_run.logs_url = (
            "https://api.github.com/repos/test/repo/actions/runs/123456789/logs"
        )
        mock_repo.get_workflow_run.return_value = mock_run

        # Create a mock ZIP file with log content
        zip_buffer = io.BytesIO()
        with zipfile.ZipFile(zip_buffer, "w") as zip_file:
            zip_file.writestr("test/1_Setup.txt", "Setting up test environment...\n")
            zip_file.writestr(
                "test/2_Run tests.txt", "Running tests...\nTest failed: assertion error"
            )
            zip_file.writestr("build/1_Setup.txt", "Setting up build environment...")

        zip_buffer.seek(0)

        # Mock HTTP response
        mock_response = Mock()
        mock_response.content = zip_buffer.getvalue()
        mock_response.raise_for_status = Mock()
        mock_response.history = []
        mock_requests.return_value = mock_response

        # Test the method
        result = ci_manager.get_run_logs(123456789)

        # Verify the result contains all logs
        expected = {
            "test/1_Setup.txt": "Setting up test environment...\n",
            "test/2_Run tests.txt": "Running tests...\nTest failed: assertion error",
            "build/1_Setup.txt": "Setting up build environment...",
        }
        assert result == expected

        # Verify API calls
        mock_repo.get_workflow_run.assert_called_once_with(123456789)

    def test_invalid_run_id(self, ci_manager: CIResultsManager) -> None:
        """Test with invalid run ID raises ValueError."""
        # Test negative run ID - raises ValueError
        with pytest.raises(ValueError, match="Invalid workflow run ID: -1"):
            ci_manager.get_run_logs(-1)

        # Test zero run ID - raises ValueError
        with pytest.raises(ValueError, match="Invalid workflow run ID: 0"):
            ci_manager.get_run_logs(0)
