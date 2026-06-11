import pytest
from pathlib import Path

from app.core.scanner import ScanLimitExceeded, count_lines, detect_language, scan_repository


def test_scan_repository_indexes_supported_text_files(tmp_path: Path) -> None:
    (tmp_path / "src").mkdir()
    (tmp_path / "src" / "main.ts").write_text("import './style.css'\nconsole.log('hi')\n")
    (tmp_path / "src" / "style.css").write_text("body { color: black; }\n")
    (tmp_path / "README.md").write_text("# Demo\n")

    result = scan_repository(tmp_path)

    paths = [file.path for file in result.files]
    assert paths == ["README.md", "src/main.ts", "src/style.css"]
    assert result.files[1].language == "TypeScript"
    assert result.files[1].line_count == 2


def test_scan_repository_skips_generated_sensitive_and_binary_files(tmp_path: Path) -> None:
    (tmp_path / "node_modules").mkdir()
    (tmp_path / "node_modules" / "lib.js").write_text("module.exports = {}\n")
    (tmp_path / ".env").write_text("SECRET=value\n")
    (tmp_path / "image.png").write_bytes(b"\x89PNG\r\n")
    (tmp_path / "app.py").write_text("print('hello')\n")

    result = scan_repository(tmp_path)

    assert [file.path for file in result.files] == ["app.py"]
    # node_modules is pruned at the walk level — files inside are invisible (not in skipped)
    scanned_paths = {file.path for file in result.files} | {file.path for file in result.skipped}
    assert "node_modules/lib.js" not in scanned_paths
    skipped = {file.path: file.reason for file in result.skipped}
    assert skipped[".env"] == "excluded-file:.env"
    assert skipped["image.png"] == "excluded-pattern:*.png"


def test_detect_language_unknown_extension() -> None:
    assert detect_language(Path("example.unknown")) is None


def test_count_lines_handles_empty_and_trailing_newline() -> None:
    assert count_lines("") == 0
    assert count_lines("one") == 1
    assert count_lines("one\n") == 1
    assert count_lines("one\ntwo") == 2


def test_scan_repository_excludes_secret_bearing_files(tmp_path: Path) -> None:
    # SEC-002: these files must never appear in scan results (raw content leaks via API)
    secret_files = {
        "server.pem": "-----BEGIN PRIVATE KEY-----\nMIIEv...\n",
        "private.key": "-----BEGIN RSA PRIVATE KEY-----\nMIIE...\n",
        "server.crt": "-----BEGIN CERTIFICATE-----\nMIID...\n",
        "bundle.p12": "binary-ish-content",
        "bundle.pfx": "binary-ish-content",
        ".netrc": "machine api.example.com login user password secret\n",
        ".npmrc": "//registry.npmjs.org/:_authToken=npm_abc123\n",
        ".pypirc": "[pypi]\nusername = user\npassword = secret\n",
        "id_rsa": "-----BEGIN RSA PRIVATE KEY-----\nMIIE...\n",
        "id_ed25519": "-----BEGIN OPENSSH PRIVATE KEY-----\nb3Bl...\n",
        ".env.test": "TEST_SECRET=value\n",
        ".env.staging": "STAGING_SECRET=value\n",
        ".env.example": "API_KEY=your-key-here\n",
        "app.py": "print('safe')\n",
    }
    for name, content in secret_files.items():
        (tmp_path / name).write_text(content, encoding="utf-8")

    result = scan_repository(tmp_path)

    scanned = {f.path for f in result.files}
    skipped = {f.path for f in result.skipped}
    assert scanned == {"app.py"}
    for secret in secret_files:
        if secret != "app.py":
            assert secret in skipped, f"Expected {secret!r} to be skipped"


def test_scan_repository_raises_when_file_limit_exceeded(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # SEC-004: a repo larger than GITTO_SCAN_FILE_LIMIT must raise ScanLimitExceeded
    # rather than loading the full tree into memory.
    monkeypatch.setenv("GITTO_SCAN_FILE_LIMIT", "3")
    for i in range(4):
        (tmp_path / f"file{i}.py").write_text(f"x = {i}\n")

    with pytest.raises(ScanLimitExceeded, match="over 3 files"):
        scan_repository(tmp_path)


def test_scan_repository_does_not_raise_at_exactly_the_limit(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("GITTO_SCAN_FILE_LIMIT", "3")
    for i in range(3):
        (tmp_path / f"file{i}.py").write_text(f"x = {i}\n")

    result = scan_repository(tmp_path)
    assert len(result.files) == 3


def test_scan_repository_file_limit_ignores_excluded_dirs(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # SEC-004 / c32ffe2: excluded dirs must not count against the file-count cap.
    # Before the fix, node_modules entries inflated the count causing false ScanLimitExceeded.
    monkeypatch.setenv("GITTO_SCAN_FILE_LIMIT", "3")
    nm = tmp_path / "node_modules"
    nm.mkdir()
    for i in range(100):
        (nm / f"lib{i}.js").write_text(f"module.exports = {i}\n")
    for i in range(3):
        (tmp_path / f"app{i}.py").write_text(f"x = {i}\n")

    result = scan_repository(tmp_path)  # must NOT raise ScanLimitExceeded
    assert len(result.files) == 3


def test_scan_repository_skips_files_beyond_depth_limit(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("GITTO_SCAN_DEPTH_LIMIT", "2")
    (tmp_path / "top.py").write_text("x = 1\n")
    deep = tmp_path / "a" / "b" / "c"
    deep.mkdir(parents=True)
    (deep / "nested.py").write_text("y = 2\n")

    result = scan_repository(tmp_path)

    scanned = {f.path for f in result.files}
    skipped = {f.path: f.reason for f in result.skipped}
    assert "top.py" in scanned
    assert "a/b/c/nested.py" not in scanned
    assert skipped.get("a/b/c/nested.py") == "depth-exceeded"


def test_scan_repository_skips_broken_symlinks_without_raising(tmp_path: Path) -> None:
    # bc81a75: OSError (superset of FileNotFoundError) must be caught when reading
    # file contents — broken symlinks (target absent from shallow clone) caused
    # scan_repository() to crash before this fix.
    (tmp_path / "real.py").write_text("def hello(): pass\n")
    broken = tmp_path / "broken_link.py"
    broken.symlink_to(tmp_path / "nonexistent_target.py")  # target does not exist

    result = scan_repository(tmp_path)  # must NOT raise

    scanned = {f.path for f in result.files}
    skipped = {f.path: f.reason for f in result.skipped}
    assert "real.py" in scanned
    assert "broken_link.py" not in scanned
    assert skipped.get("broken_link.py") == "unreadable"
