from __future__ import annotations

import json
import os
from datetime import timedelta
from pathlib import Path
from unittest.mock import patch

import pytest
from tests.test_resolver import MATRIX

from rigsolve.cli import main
from rigsolve.detect import (
    DetectionIssue,
    DriverInfo,
    GPUDevice,
    InstalledEnvironment,
    InstalledPackage,
    MachineProfile,
    PlatformInfo,
    TorchBuild,
)
from rigsolve.diagnose import CheckReport, Violation
from rigsolve.matrix import MatrixStore, dump_matrix, load_bundled
from rigsolve.report import format_profile, format_smoke_results
from rigsolve.verify.smoke import SmokeResult
from rigsolve.verify.tiers import VerificationTier


def matrix_path(tmp_path: Path) -> Path:
    path = tmp_path / "matrix.toml"
    path.write_text(MATRIX, encoding="utf-8")
    return path


def rich_profile() -> MachineProfile:
    return MachineProfile(
        gpus=(GPUDevice(0, "RTX 4090", "sm_89", 24564),),
        driver=DriverInfo("560.35", "12.6"),
        platform=PlatformInfo(
            os="linux",
            architecture="x86_64",
            glibc_version="2.35",
            python_version="3.12",
            python_abi_tag="cp312",
            is_container=True,
            container_runtime="docker",
        ),
        installed=InstalledEnvironment(
            packages=(InstalledPackage("torch", "2.6.0"),),
            torch=TorchBuild("2.6.0", "12.4.1", False, ("sm_89",)),
        ),
        issues=(DetectionIssue("toolkit", "missing", "nvcc not found", "info"),),
    )


def test_profile_and_smoke_reports_cover_success_failure_and_unknown() -> None:
    text = format_profile(rich_profile())
    assert "RTX 4090" in text
    assert "driver supports CUDA" in text
    assert "cxx11abi FALSE" in text
    assert "docker" in text
    assert "nvcc not found" in text

    results = (
        SmokeResult("torch", True, VerificationTier.RUNS, version="2.6.0"),
        SmokeResult(
            "flash-attn",
            False,
            VerificationTier.INSTALLS,
            error="undefined symbol",
        ),
    )
    output = format_smoke_results(results)
    assert "GPU-tested" in output
    assert "undefined symbol" in output
    assert "No supported" in format_smoke_results(())


def test_detect_cli_json(monkeypatch, capsys) -> None:
    monkeypatch.setattr("rigsolve.cli.detect_machine_profile", rich_profile)
    assert main(("detect", "--json")) == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload["gpus"][0]["compute_capability"] == "sm_89"


def test_check_cli_prints_repair_status(monkeypatch, tmp_path, capsys) -> None:
    monkeypatch.setattr("rigsolve.cli.detect_machine_profile", rich_profile)
    monkeypatch.setattr(
        "rigsolve.cli.check_environment",
        lambda *args, **kwargs: CheckReport(
            violations=(
                Violation(
                    "cuda-line-mismatch",
                    ("torch", "flash-attn"),
                    "CUDA lines disagree",
                    fix="resolve both",
                ),
            )
        ),
    )
    code = main(("--matrix", str(matrix_path(tmp_path)), "check", "--fix"))
    output = capsys.readouterr().out
    assert code == 2
    assert "CUDA lines disagree" in output
    assert "No automatic repair plan" in output


def test_verify_cli_writes_inspectable_contribution(monkeypatch, tmp_path, capsys) -> None:
    monkeypatch.setattr("rigsolve.cli.detect_machine_profile", rich_profile)
    monkeypatch.setattr(
        "rigsolve.cli.verify_packages",
        lambda *args, **kwargs: (
            SmokeResult("torch", True, VerificationTier.IMPORTS, version="2.6.0"),
        ),
    )
    destination = tmp_path / "verification.json"
    code = main(
        (
            "--matrix",
            str(matrix_path(tmp_path)),
            "verify",
            "--package",
            "torch",
            "--no-gpu",
            "--contribute",
            "--contribution-file",
            str(destination),
        )
    )
    assert code == 0
    assert json.loads(destination.read_text(encoding="utf-8"))["results"][0]["tier"] == 2
    assert "nothing was uploaded" in capsys.readouterr().err


def test_verify_cli_can_contribute_a_failed_probe(monkeypatch, tmp_path) -> None:
    monkeypatch.setattr("rigsolve.cli.detect_machine_profile", rich_profile)
    monkeypatch.setattr(
        "rigsolve.cli.verify_packages",
        lambda *args, **kwargs: (SmokeResult("torch", False, None, error="ModuleNotFoundError"),),
    )
    destination = tmp_path / "verification.json"

    code = main(
        (
            "--matrix",
            str(matrix_path(tmp_path)),
            "verify",
            "--package",
            "torch",
            "--contribute",
            "--contribution-file",
            str(destination),
        )
    )

    assert code == 2
    assert json.loads(destination.read_text(encoding="utf-8"))["results"][0]["ok"] is False


def test_verify_contribution_write_failure_preserves_existing_file(
    monkeypatch, tmp_path, capsys
) -> None:
    monkeypatch.setattr("rigsolve.cli.detect_machine_profile", rich_profile)
    monkeypatch.setattr(
        "rigsolve.cli.verify_packages",
        lambda *args, **kwargs: (
            SmokeResult("torch", True, VerificationTier.IMPORTS, version="2.6.0"),
        ),
    )
    matrix = matrix_path(tmp_path)
    destination = tmp_path / "verification.json"
    original = b'{"existing": true}\n'
    destination.write_bytes(original)

    def interrupt_fsync(_descriptor: int) -> None:
        raise OSError("simulated contribution fsync failure")

    monkeypatch.setattr(os, "fsync", interrupt_fsync)
    code = main(
        (
            "--matrix",
            str(matrix),
            "verify",
            "--package",
            "torch",
            "--no-gpu",
            "--contribute",
            "--contribution-file",
            str(destination),
        )
    )

    assert code == 2
    assert destination.read_bytes() == original
    assert not tuple(tmp_path.glob(".verification.json.*.tmp"))
    assert "simulated contribution fsync failure" in capsys.readouterr().err


def test_verify_cli_with_no_supported_installed_packages_is_not_success(
    monkeypatch, tmp_path, capsys
) -> None:
    profile = MachineProfile(
        platform=PlatformInfo(os="linux", architecture="x86_64", python_version="3.12")
    )
    monkeypatch.setattr("rigsolve.cli.detect_machine_profile", lambda: profile)
    assert main(("--matrix", str(matrix_path(tmp_path)), "verify")) == 2
    output = capsys.readouterr().out
    assert "No supported installed packages" in output
    assert "--package" in output


def test_verify_cli_does_not_write_a_contribution_without_results(
    monkeypatch, tmp_path, capsys
) -> None:
    profile = MachineProfile(
        platform=PlatformInfo(os="linux", architecture="x86_64", python_version="3.12")
    )
    monkeypatch.setattr("rigsolve.cli.detect_machine_profile", lambda: profile)
    destination = tmp_path / "verification.json"

    code = main(
        (
            "--matrix",
            str(matrix_path(tmp_path)),
            "verify",
            "--contribute",
            "--contribution-file",
            str(destination),
        )
    )

    assert code == 2
    assert not destination.exists()
    assert "No supported installed packages" in capsys.readouterr().out


def test_matrix_show_and_add_commands(tmp_path, capsys) -> None:
    source = matrix_path(tmp_path)
    assert main(("--matrix", str(source), "matrix", "show", "--package", "torch", "--json")) == 0
    assert "TorchBuildFact" in capsys.readouterr().out

    bundled = tmp_path / "bundled.toml"
    bundled.write_text(dump_matrix(load_bundled()), encoding="utf-8")
    assert (
        main(("--matrix", str(bundled), "matrix", "show", "--package", "flash_attn", "--json")) == 0
    )
    assert "KnownBrokenFact" in capsys.readouterr().out

    destination = tmp_path / "merged.toml"
    assert (
        main(
            (
                "--matrix",
                str(source),
                "matrix",
                "add",
                str(source),
                "--destination",
                str(destination),
            )
        )
        == 0
    )
    assert destination.exists()
    assert "Validated and wrote" in capsys.readouterr().out


@pytest.mark.parametrize(("age", "status"), [(0, 0), (90, 0), (91, 4)])
def test_doctor_matrix_age_boundary(age, status, monkeypatch, tmp_path, capsys) -> None:
    source = matrix_path(tmp_path)
    generated = MatrixStore.load(source).metadata.generated_date
    monkeypatch.setattr("rigsolve.cli.detect_machine_profile", rich_profile)
    with patch("rigsolve.doctor.date") as clock:
        clock.today.return_value = generated + timedelta(days=age)
        assert main(("--matrix", str(source), "doctor")) == status
    doctor = capsys.readouterr().out
    assert "matrix:" in doctor
    assert "platform:" in doctor
    assert f"{age} days ago" in doctor
    assert ("rigsolve matrix update" in doctor) == (status == 4)


def test_matrix_show_missing_package_fails_actionably(tmp_path, capsys) -> None:
    source = matrix_path(tmp_path)

    code = main(
        (
            "--matrix",
            str(source),
            "matrix",
            "show",
            "--package",
            "definitely-missing",
        )
    )

    captured = capsys.readouterr()
    assert code == 64
    assert "no matrix facts found for package 'definitely-missing'" in captured.err
    assert "rigsolve matrix stats" in captured.err
    assert captured.out == ""
