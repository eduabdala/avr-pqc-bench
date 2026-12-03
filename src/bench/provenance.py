"""Reproducibility and provenance utilities for self-contained experiment bundles.

Generates:
  - metadata.json      (git commit, toolchain versions, SUT boundary, scope *IDN?, integrity counts)
  - code/              (git_commit.txt, git_diff.patch, src_snapshot.tar.gz)
  - SHA256SUMS         (deterministic SHA-256 checksums for all artifacts inside exp_dir)
"""

from __future__ import annotations

import hashlib
import json
import os
import platform
import shutil
import socket
import subprocess
import sys
import tarfile
from pathlib import Path


def file_sha256(path: str | Path) -> str | None:
    """Return hex SHA-256 digest of a file, or None if missing."""
    p = Path(path)
    if not p.is_file():
        return None
    h = hashlib.sha256()
    with open(p, "rb") as fh:
        for chunk in iter(lambda: fh.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def _run_git(repo_root: Path, *args: str) -> tuple[int, str]:
    try:
        res = subprocess.run(
            ["git", "-C", str(repo_root), *args],
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            timeout=10,
        )
        return res.returncode, res.stdout
    except (OSError, subprocess.SubprocessError):
        return 1, ""


def collect_git_info(repo_root: str | Path) -> dict:
    """Inspect current git HEAD, branch, dirty flag, and working-tree diff."""
    root = Path(repo_root)
    rc_h, commit = _run_git(root, "rev-parse", "HEAD")
    rc_b, branch = _run_git(root, "rev-parse", "--abbrev-ref", "HEAD")
    rc_s, status = _run_git(root, "status", "--porcelain")
    rc_d, diff = _run_git(root, "diff", "HEAD")
    status_clean = status.strip()
    return {
        "available": rc_h == 0,
        "commit": commit.strip() if rc_h == 0 else None,
        "branch": branch.strip() if rc_b == 0 else None,
        "dirty": bool(status_clean) if rc_s == 0 else None,
        "status_porcelain": status_clean,
        "diff_patch": diff if rc_d == 0 else "",
    }


def write_code_snapshot(exp_dir: str | Path, repo_root: str | Path, git_info: dict | None = None) -> dict:
    """Freeze source code + git provenance into exp_dir/code/ for archival reproducibility."""
    exp_path = Path(exp_dir)
    root = Path(repo_root)
    info = git_info if git_info is not None else collect_git_info(root)
    code_dir = exp_path / "code"
    code_dir.mkdir(parents=True, exist_ok=True)

    commit_txt = code_dir / "git_commit.txt"
    commit_txt.write_text(
        f"commit: {info.get('commit') or 'unknown'}\n"
        f"branch: {info.get('branch') or 'unknown'}\n"
        f"dirty: {info.get('dirty')}\n"
        + (f"\n# git status --porcelain\n{info['status_porcelain']}\n" if info.get("status_porcelain") else ""),
        encoding="utf-8",
    )

    patch_path = code_dir / "git_diff.patch"
    patch_path.write_text(info.get("diff_patch") or "", encoding="utf-8")

    # Archive src/, Snakefile, and analysis/ (excluding build outputs & __pycache__)
    archive_path = code_dir / "src_snapshot.tar.gz"
    skip_dirs = {"build", "__pycache__", ".snakemake", "node_modules", ".git"}

    def _tar_filter(tarinfo: tarfile.TarInfo) -> tarfile.TarInfo | None:
        parts = set(Path(tarinfo.name).parts)
        if parts & skip_dirs or tarinfo.name.endswith(".pyc"):
            return None
        return tarinfo

    with tarfile.open(archive_path, "w:gz") as tar:
        for rel in ("Snakefile", "src", "analysis"):
            src_item = root / rel
            if src_item.exists():
                tar.add(src_item, arcname=rel, filter=_tar_filter)

    return {
        "git_commit_file": str(commit_txt.relative_to(exp_path)),
        "git_diff_file": str(patch_path.relative_to(exp_path)),
        "src_snapshot_file": str(archive_path.relative_to(exp_path)),
        "src_snapshot_sha256": file_sha256(archive_path),
    }


def copy_config_snapshot(exp_dir: str | Path, config_path: str | Path) -> str | None:
    """Copy the exact config.yaml used for the campaign into exp_dir/config.yaml."""
    src = Path(config_path)
    if not src.is_file():
        return None
    dst = Path(exp_dir) / "config.yaml"
    shutil.copyfile(src, dst)
    return str(dst)


def collect_host_info(repo_root: str | Path) -> dict:
    """Gather host OS, kernel, Python, and Nix flake.lock hash."""
    root = Path(repo_root)
    return {
        "hostname": socket.gethostname(),
        "os": platform.platform(),
        "kernel": platform.release(),
        "machine": platform.machine(),
        "python_version": sys.version.split()[0],
        "nix_flake_lock_sha256": file_sha256(root / "src" / "flake.lock"),
    }


def write_metadata(exp_dir: str | Path, metadata: dict) -> Path:
    """Write exp_dir/metadata.json with stable indentation."""
    out = Path(exp_dir) / "metadata.json"
    out.write_text(json.dumps(metadata, indent=2, sort_keys=False) + "\n", encoding="utf-8")
    return out


def write_sha256sums(exp_dir: str | Path) -> Path:
    """Compute SHA-256 checksums for every file inside exp_dir (sorted relative paths)."""
    root = Path(exp_dir)
    lines: list[str] = []
    for p in sorted(root.rglob("*")):
        if not p.is_file() or p.name == "SHA256SUMS":
            continue
        digest = file_sha256(p)
        rel = p.relative_to(root).as_posix()
        lines.append(f"{digest}  {rel}")
    out = root / "SHA256SUMS"
    out.write_text("\n".join(lines) + ("\n" if lines else ""), encoding="utf-8")
    return out
