"""Built-in automatic update checker and one-click installer downloader."""

from __future__ import annotations

import hashlib
import json
import re
import tempfile
import urllib.error
import urllib.request
from dataclasses import dataclass
from pathlib import Path

from PySide6.QtCore import QThread, Signal


# Built-in official release endpoint (no manual URL or file needed from users)
DEFAULT_UPDATE_URL = "https://api.github.com/repos/boengpaemeanchey-blip/Sokkung/releases"


@dataclass
class UpdateInfo:
    """Metadata describing an available update release."""

    version: str
    download_url: str
    notes: str = ""
    sha256: str = ""
    sha256_url: str = ""


def parse_version_tuple(version_str: str) -> tuple[int, ...]:
    """Parse semantic version string like 'v1.0.2' into comparable integer tuple."""
    nums = [int(n) for n in re.findall(r"\d+", version_str or "0")]
    return tuple(nums) if nums else (0,)


def is_newer_version(remote_version: str, current_version: str) -> bool:
    """Return True if remote_version is strictly newer than current_version."""
    r = list(parse_version_tuple(remote_version))
    c = list(parse_version_tuple(current_version))
    max_len = max(len(r), len(c))
    r.extend([0] * (max_len - len(r)))
    c.extend([0] * (max_len - len(c)))
    return tuple(r) > tuple(c)


def _asset_sha256(asset: dict, assets: list[dict]) -> tuple[str, str]:
    """Return (sha256_hex, sha256_sidecar_url) for a GitHub release asset.

    GitHub reports a "digest" ("sha256:<hex>") for each uploaded asset. As a
    fallback, a sidecar asset named "<installer>.sha256" can be published.
    """
    digest = str(asset.get("digest", "") or "").strip().lower()
    if digest.startswith("sha256:") and re.fullmatch(r"[0-9a-f]{64}", digest[7:]):
        return digest[7:], ""
    sidecar_name = f"{asset.get('name', '')}.sha256".lower()
    sidecar = next((a for a in assets if str(a.get("name", "")).lower() == sidecar_name), None)
    return "", str(sidecar.get("browser_download_url", "")) if sidecar else ""


def _parse_sha256_text(text: str) -> str:
    """Extract the first 64-char hex digest from a .sha256 file's text."""
    m = re.search(r"\b[0-9a-fA-F]{64}\b", text or "")
    return m.group(0).lower() if m else ""


def fetch_update_info(endpoint_url: str = DEFAULT_UPDATE_URL, timeout: int = 10) -> UpdateInfo | None:
    """Fetch latest release metadata. Returns None if no published update exists yet (404)."""
    req = urllib.request.Request(
        endpoint_url,
        headers={"User-Agent": "ONC-Caption-Studio-Updater/1.0"},
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            data = json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        if exc.code == 404:
            return None
        raise RuntimeError(f"Server error ({exc.code})") from exc
    except urllib.error.URLError as exc:
        raise ConnectionError("NO_INTERNET") from exc

    # GitHub Releases list format (/repos/<owner>/<repo>/releases)
    if isinstance(data, list):
        best_info: UpdateInfo | None = None
        for rel in data:
            if rel.get("draft") or rel.get("prerelease"):
                continue
            tag = str(rel.get("tag_name", "") or "")
            ver_tuple = parse_version_tuple(tag)
            if ver_tuple == (0,):
                continue
            exe_asset = next(
                (
                    a
                    for a in rel.get("assets", [])
                    if str(a.get("name", "")).lower().endswith(".exe")
                ),
                None,
            )
            if not exe_asset:
                continue
            sha, sha_url = _asset_sha256(exe_asset, rel.get("assets", []))
            cand = UpdateInfo(
                version=tag.lstrip("vV"),
                download_url=str(exe_asset.get("browser_download_url", "")),
                notes=str(rel.get("body", "") or ""),
                sha256=sha,
                sha256_url=sha_url,
            )
            if best_info is None or is_newer_version(cand.version, best_info.version):
                best_info = cand
        return best_info

    # GitHub Releases single object format (/releases/latest)
    if "tag_name" in data and "assets" in data:
        version = str(data.get("tag_name", "0.0.0")).lstrip("vV")
        notes = str(data.get("body", "") or "")
        exe_asset = next(
            (
                a
                for a in data.get("assets", [])
                if str(a.get("name", "")).lower().endswith(".exe")
            ),
            None,
        )
        dl_url = str(exe_asset.get("browser_download_url", "")) if exe_asset else ""
        if not dl_url:
            return None
        sha, sha_url = _asset_sha256(exe_asset, data.get("assets", []))
        return UpdateInfo(version=version, download_url=dl_url, notes=notes, sha256=sha, sha256_url=sha_url)

    # Generic JSON manifest format
    version = str(data.get("version", "0.0.0")).lstrip("vV")
    dl_url = str(data.get("download_url", "") or "").strip()
    notes = str(data.get("notes", "") or "")
    sha256 = str(data.get("sha256", "") or "").strip().lower()
    if not version or not dl_url:
        return None
    return UpdateInfo(version=version, download_url=dl_url, notes=notes, sha256=sha256)


class UpdateCheckWorker(QThread):
    """Background worker checking for newer releases automatically."""

    check_finished = Signal(bool, bool, object)  # success, has_update, UpdateInfo|error_code

    def __init__(self, current_version: str, endpoint_url: str = DEFAULT_UPDATE_URL, parent=None) -> None:
        super().__init__(parent)
        self.current_version = current_version
        self.endpoint_url = endpoint_url

    def run(self) -> None:
        try:
            info = fetch_update_info(self.endpoint_url)
            if info is None:
                self.check_finished.emit(True, False, None)
                return
            newer = is_newer_version(info.version, self.current_version)
            self.check_finished.emit(True, newer, info)
        except Exception as exc:
            self.check_finished.emit(False, False, str(exc))


class UpdateDownloadWorker(QThread):
    """Background worker downloading the new Setup.exe installer."""

    progress = Signal(int)
    download_finished = Signal(bool, str)  # success, local_installer_path_or_error

    def __init__(self, info: UpdateInfo, parent=None) -> None:
        super().__init__(parent)
        self.info = info
        self._cancelled = False

    def request_cancel(self) -> None:
        self._cancelled = True

    def run(self) -> None:
        try:
            dl = self.info.download_url.strip()
            out_dir = Path(tempfile.gettempdir()) / "ONC_Caption_Studio_Updates"
            out_dir.mkdir(parents=True, exist_ok=True)
            target = out_dir / f"ONC_Caption_Studio_Setup_v{self.info.version}.exe"

            req = urllib.request.Request(
                dl,
                headers={"User-Agent": "ONC-Caption-Studio-Updater/1.0"},
            )
            with urllib.request.urlopen(req, timeout=30) as resp:
                total = int(resp.headers.get("Content-Length") or 0)
                downloaded = 0
                with target.open("wb") as fh:
                    while True:
                        if self._cancelled:
                            raise InterruptedError("Cancelled")
                        chunk = resp.read(65536)
                        if not chunk:
                            break
                        fh.write(chunk)
                        downloaded += len(chunk)
                        if total > 0:
                            self.progress.emit(min(99, int(downloaded / total * 100)))
            self.progress.emit(100)

            expected = self.info.sha256.strip().lower()
            if not expected and self.info.sha256_url:
                sreq = urllib.request.Request(
                    self.info.sha256_url,
                    headers={"User-Agent": "ONC-Caption-Studio-Updater/1.0"},
                )
                with urllib.request.urlopen(sreq, timeout=30) as sresp:
                    expected = _parse_sha256_text(sresp.read(4096).decode("utf-8", errors="replace"))
            if not expected:
                target.unlink(missing_ok=True)
                raise ValueError("Update has no SHA-256 checksum, so it cannot be verified. Download it from GitHub manually.")
            hasher = hashlib.sha256()
            with target.open("rb") as fh:
                for block in iter(lambda: fh.read(1024 * 1024), b""):
                    hasher.update(block)
            if hasher.hexdigest().lower() != expected:
                target.unlink(missing_ok=True)
                raise ValueError("SHA-256 verification failed for downloaded update.")

            self.download_finished.emit(True, str(target))
        except Exception as exc:
            self.download_finished.emit(False, str(exc))
