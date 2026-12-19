"""Checks that the auto-updater finds and enforces SHA-256 checksums."""

from __future__ import annotations

import hashlib
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app.updater import UpdateDownloadWorker, UpdateInfo, _asset_sha256, _parse_sha256_text


def main() -> int:
    hex_a = "ab" * 32
    exe = {"name": "ONC_Caption_Studio_Setup.exe", "digest": f"sha256:{hex_a}", "browser_download_url": "x"}
    assert _asset_sha256(exe, [exe]) == (hex_a, "")

    bare = {"name": "ONC_Caption_Studio_Setup.exe"}
    side = {"name": "ONC_Caption_Studio_Setup.exe.sha256", "browser_download_url": "https://example/s"}
    assert _asset_sha256(bare, [bare, side]) == ("", "https://example/s")
    assert _asset_sha256(bare, [bare]) == ("", "")
    assert _parse_sha256_text(("CD" * 32) + "  ONC_Caption_Studio_Setup.exe\n") == "cd" * 32

    with tempfile.TemporaryDirectory() as td:
        payload = Path(td) / "setup.exe"
        payload.write_bytes(b"fake installer")
        good = hashlib.sha256(payload.read_bytes()).hexdigest()
        url = payload.as_uri()

        for sha, expect_ok in ((good, True), ("00" * 32, False), ("", False)):
            w = UpdateDownloadWorker(UpdateInfo(version="9.9.9", download_url=url, sha256=sha))
            result: list[tuple[bool, str]] = []
            w.download_finished.connect(lambda ok, msg: result.append((ok, msg)))
            w.run()  # run synchronously; signals deliver directly
            assert result and result[0][0] is expect_ok, (sha, result)
            target = Path(tempfile.gettempdir()) / "ONC_Caption_Studio_Updates" / "ONC_Caption_Studio_Setup_v9.9.9.exe"
            assert target.is_file() is expect_ok, "unverified installer must be deleted"
            target.unlink(missing_ok=True)

    print("Updater checksum tests passed.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
