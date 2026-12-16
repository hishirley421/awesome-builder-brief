from __future__ import annotations

import shutil
from pathlib import Path

from setuptools import setup
from setuptools.command.build_py import build_py as _build_py

REPO_ROOT = Path(__file__).resolve().parent
BUNDLED_ASSET_DIRS = ("config", "prompts", "samples")
IGNORED_PATTERNS = shutil.ignore_patterns("__pycache__", "*.pyc", ".DS_Store")


def _iter_bundled_assets(repo_root: Path) -> list[tuple[Path, Path]]:
    assets: list[tuple[Path, Path]] = []
    for dirname in BUNDLED_ASSET_DIRS:
        src_dir = repo_root / dirname
        if not src_dir.is_dir():
            continue
        for src_file in sorted(src_dir.rglob("*")):
            if not src_file.is_file():
                continue
            if src_file.name == ".DS_Store" or src_file.suffix == ".pyc":
                continue
            if "__pycache__" in src_file.parts:
                continue
            rel = src_file.relative_to(repo_root)
            assets.append((src_file, rel))
    return assets


class BuildPyWithAssets(_build_py):
    """Bundle repo-root config/, prompts/, and samples/ inside builder_brief in wheels."""

    def run(self) -> None:
        super().run()
        if getattr(self, "editable_mode", False) or not self.build_lib:
            return
        target_pkg_dir = Path(self.build_lib) / "builder_brief"
        for dirname in BUNDLED_ASSET_DIRS:
            src_dir = REPO_ROOT / dirname
            if not src_dir.is_dir():
                continue
            dst_dir = target_pkg_dir / dirname
            if dst_dir.exists():
                shutil.rmtree(dst_dir)
            shutil.copytree(src_dir, dst_dir, ignore=IGNORED_PATTERNS)

    def get_outputs(self, include_bytecode: bool = True) -> list[str]:
        outputs = list(super().get_outputs(include_bytecode=include_bytecode))
        if getattr(self, "editable_mode", False) or not self.build_lib:
            return outputs
        target_pkg_dir = Path(self.build_lib) / "builder_brief"
        existing = set(outputs)
        for _src_file, rel in _iter_bundled_assets(REPO_ROOT):
            dest = str(target_pkg_dir / rel)
            if dest not in existing:
                outputs.append(dest)
                existing.add(dest)
        return outputs


if __name__ == "__main__":
    setup(cmdclass={"build_py": BuildPyWithAssets})
