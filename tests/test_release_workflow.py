"""Static integrity tests for .github/workflows/release.yml.

PyYAML is not a dependency of this repo (checked pyproject.toml and the
venv), so these tests assert on the workflow text directly rather than
parsing YAML. Keep them dependency-free.
"""

from __future__ import annotations

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
RELEASE = (ROOT / ".github" / "workflows" / "release.yml").read_text(encoding="utf-8")

EXPECTED_PINS = {
    "actions/checkout": "3d3c42e5aac5ba805825da76410c181273ba90b1",
    "astral-sh/setup-uv": "37802adc94f370d6bfd71619e3f0bf239e1f3b78",
    "docker/setup-buildx-action": "f87e5991a6d7451dcb8d9637bfbc97413f497069",
    "docker/login-action": "8aa5831fb8d48d8f76594c7ddde61ae58019f550",
    "docker/build-push-action": "c3c9e263c25d99ce0380d002d59b67737d91b0dc",
}
_USES = re.compile(r"uses:\s+(\S+)")
_SHA_PIN = re.compile(r"^[0-9a-f]{40}$")


def _job_block(job: str) -> str:
    """Return the lines of one job under jobs: (2-space indent)."""
    lines = RELEASE.splitlines()
    start = next(i for i, line in enumerate(lines) if line == f"  {job}:")
    end = len(lines)
    for i in range(start + 1, len(lines)):
        if re.match(r"^  [A-Za-z][\w-]*:\s*$", lines[i]):
            end = i
            break
    return "\n".join(lines[start:end])


def _job_permissions(job: str) -> dict[str, str]:
    block = _job_block(job)
    match = re.search(r"^    permissions:\n((?:^      [\w-]+: [\w]+\n?)+)", block, re.MULTILINE)
    assert match is not None, f"{job} job has no permissions block"
    permissions: dict[str, str] = {}
    for line in match.group(1).splitlines():
        key, _, value = line.strip().partition(": ")
        permissions[key] = value.strip()
    return permissions


def test_every_action_is_sha_pinned() -> None:
    uses = _USES.findall(RELEASE)
    assert uses, "release.yml has no uses: entries"
    assert {ref.partition("@")[0] for ref in uses} == set(EXPECTED_PINS)
    for ref in uses:
        action, _, pin = ref.partition("@")
        assert _SHA_PIN.fullmatch(pin), f"{action} is not pinned to a 40-hex SHA: {ref}"
        assert pin == EXPECTED_PINS[action], f"{action} pin drifted from template: {ref}"


def test_permissions_are_least_privilege() -> None:
    head = RELEASE.split("jobs:", 1)[0]
    assert not re.search(r"^permissions:", head, re.MULTILINE)
    assert not re.search(r"contents:\s*write", RELEASE)
    assert _job_permissions("test") == {"contents": "read"}
    assert _job_permissions("docker") == {
        "contents": "read",
        "packages": "write",
        "id-token": "write",
    }


def test_publish_is_not_cancellable_and_jobs_time_out() -> None:
    assert re.search(r"^  cancel-in-progress:\s*false\s*$", RELEASE, re.MULTILINE)
    assert "timeout-minutes: 15" in _job_block("test")
    assert "timeout-minutes: 20" in _job_block("docker")


def test_sbom_and_provenance_attestations_enabled() -> None:
    assert re.search(r"^\s+sbom:\s*true\s*$", RELEASE, re.MULTILINE)
    assert re.search(r"^\s+provenance:\s*true\s*$", RELEASE, re.MULTILINE)


def _gate_block() -> str:
    login_at = RELEASE.index("docker/login-action@")
    build_at = RELEASE.index("docker/build-push-action@")
    return RELEASE[login_at:build_at]


def test_immutable_version_tag_gate_between_login_and_build() -> None:
    login_at = RELEASE.index("docker/login-action@")
    gate_at = RELEASE.index("docker buildx imagetools inspect")
    build_at = RELEASE.index("docker/build-push-action@")
    assert login_at < gate_at < build_at
    gate = RELEASE[login_at:build_at]
    assert "${{ steps.meta.outputs.version }}" in gate
    assert "${{ steps.meta.outputs.image }}" in gate
    assert re.search(r"^[ \t]+id:[ \t]*version-tag[ \t]*$", gate, re.MULTILINE)
    # The floating :latest tag is retained by design.
    assert ":latest" in RELEASE


def test_existing_version_tag_skips_publish_instead_of_failing() -> None:
    gate = _gate_block()
    inspect_at = gate.index("docker buildx imagetools inspect")
    elif_at = gate.index("elif grep")
    success_branch = gate[inspect_at:elif_at]
    # Existing immutable version tag is a graceful no-op skip: record
    # publish=false, emit a notice, and exit 0 instead of failing the run.
    assert 'echo "publish=false" >> "$GITHUB_OUTPUT"' in success_branch
    assert "::notice::" in success_branch
    assert "already exists" in success_branch
    assert "skipping publish" in success_branch
    assert "exit 0" in success_branch
    assert "exit 1" not in success_branch
    assert "::error::" not in success_branch


def test_absent_version_tag_proceeds_and_inspect_errors_fail_closed() -> None:
    gate = _gate_block()
    inspect_at = gate.index("docker buildx imagetools inspect")
    elif_at = gate.index("elif grep")
    else_at = gate.index("else")
    assert inspect_at < elif_at < else_at
    # stderr is captured to a file, never discarded to /dev/null.
    assert "mktemp" in gate
    assert '2>"$err_file"' in gate
    assert ">/dev/null 2>&1" not in gate
    # Only recognised not-found evidence proceeds (buildx "not found",
    # registry MANIFEST_UNKNOWN, HTTP 404), and records publish=true.
    assert re.search(r"grep -Eiq 'not found\|manifest unknown\|404'", gate)
    not_found_branch = gate[elif_at:else_at]
    assert 'echo "publish=true" >> "$GITHUB_OUTPUT"' in not_found_branch
    assert "not found; proceeding" in not_found_branch
    assert 'echo "publish=false"' not in not_found_branch
    # Fail-closed else branch: print captured stderr and abort without output.
    else_branch = gate[else_at:]
    assert "could not verify tag absence" in else_branch
    assert 'cat "$err_file"' in else_branch
    assert "::error::" in else_branch
    assert "exit 1" in else_branch
    assert "publish=" not in else_branch


def test_build_step_runs_only_when_publish_is_true() -> None:
    gate = _gate_block()
    gate_id = re.search(r"^[ \t]+id:[ \t]*(\S+)[ \t]*$", gate, re.MULTILINE)
    assert gate_id is not None
    step_id = gate_id.group(1)
    assert step_id == "version-tag"
    build_step = RELEASE[RELEASE.index("docker/build-push-action@") :]
    condition = rf"^[ \t]+if:[ \t]*steps\.{re.escape(step_id)}\.outputs\.publish == 'true'[ \t]*$"
    assert re.search(condition, build_step, re.MULTILINE)
