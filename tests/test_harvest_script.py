from __future__ import annotations

import importlib.util
import json
import os
import subprocess
import sys
from pathlib import Path
from types import ModuleType

import pytest

from rigsolve.harvest import CachedHTTPClient
from rigsolve.matrix import Source, VerificationTier, WheelFact


def _script_module() -> ModuleType:
    path = Path(__file__).parents[1] / ".github" / "scripts" / "harvest_matrix.py"
    spec = importlib.util.spec_from_file_location("rigsolve_harvest_script", path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.mark.parametrize("partial", [False, True])
def test_offline_harvest_with_incomplete_cache_fails_cleanly(tmp_path: Path, partial: bool) -> None:
    root = Path(__file__).parents[1]
    cache = tmp_path / "cache"
    if partial:
        # The first release is cached, but PyTorch discovery is missing.
        client = CachedHTTPClient(cache / "github")
        body, _ = client._paths(
            "https://api.github.com/repos/Dao-AILab/flash-attention/releases/latest"
        )
        body.parent.mkdir(parents=True)
        release = {"tag_name": "v2.8.3", "html_url": "https://example.test/release", "assets": []}
        body.write_text(json.dumps(release), encoding="utf-8")
    environment = os.environ.copy()
    environment["PYTHONPATH"] = str(root / "src")
    result = subprocess.run(
        [
            sys.executable,
            str(root / ".github" / "scripts" / "harvest_matrix.py"),
            "--matrix",
            str(root / "src" / "rigsolve" / "data" / "matrix.toml"),
            "--cache",
            str(cache),
            "--offline",
        ],
        cwd=root,
        env=environment,
        capture_output=True,
        text=True,
        check=False,
    )

    assert result.returncode != 0
    assert "Traceback" not in result.stderr
    assert "rerun without --offline to populate --cache" in result.stderr
    if partial:
        assert "pytorch/pytorch/releases/latest" in result.stderr


def test_harvester_never_downgrades_verified_evidence() -> None:
    script = _script_module()
    common = {
        "package": "example-native",
        "version": "1.0.0",
        "url": "https://example.test/example_native-1.0.0-cp312-cp312-linux_x86_64.whl",
        "filename": "example_native-1.0.0-cp312-cp312-linux_x86_64.whl",
        "python": "cp312",
        "abi": "cp312",
        "platform": "linux_x86_64",
        "sha256": "a" * 64,
    }
    verified = WheelFact(
        **common,
        tier=VerificationTier.INSTALLS,
        source=Source(
            kind="install-test",
            harvested="2026-08-15",
            url="https://example.test/runs/1",
        ),
    )
    harvested = WheelFact(
        **common,
        tier=VerificationTier.DERIVED,
        source=Source(
            kind="pypi-json",
            harvested="2026-08-15",
            url="https://pypi.org/pypi/example-native/1.0.0/json",
        ),
    )

    assert script._new_or_changed((harvested,), (verified,)) == ()


def test_harvester_preserves_immutable_artifact_identity() -> None:
    script = _script_module()
    common = {
        "package": "example-native",
        "version": "1.0.0",
        "url": "https://example.test/example_native-1.0.0-cp312-cp312-linux_x86_64.whl",
        "filename": "example_native-1.0.0-cp312-cp312-linux_x86_64.whl",
        "python": "cp312",
        "abi": "cp312",
        "platform": "linux_x86_64",
        "tier": VerificationTier.DERIVED,
        "source": Source(
            kind="pypi-json",
            harvested="2026-08-15",
            url="https://pypi.org/pypi/example-native/1.0.0/json",
        ),
    }
    existing = WheelFact(**common, sha256="a" * 64)
    changed = WheelFact(**common, sha256="b" * 64)

    assert script._new_or_changed((changed,), (existing,)) == ()
