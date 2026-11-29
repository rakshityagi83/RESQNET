"""Protect the build-only, secret-free container validation workflow.

These are static checks; the Linux image build runs separately in GitHub Actions.
"""
from pathlib import Path

import yaml


WORKFLOW_FILE = Path(__file__).resolve().parents[2] / ".github" / "workflows" / "backend-image.yml"


def _workflow():
    # BaseLoader treats the YAML key `on` as text rather than YAML 1.1 boolean.
    return yaml.load(WORKFLOW_FILE.read_text(encoding="utf-8"), Loader=yaml.BaseLoader)


def test_workflow_exists_and_parses():
    assert WORKFLOW_FILE.is_file()
    assert isinstance(_workflow(), dict)


def test_workflow_triggers_on_project_branches_and_manual_dispatch():
    triggers = _workflow()["on"]
    assert "resqnet-v2-dev" in triggers["push"]["branches"]
    assert {"main", "resqnet-v2-dev"}.issubset(set(triggers["pull_request"]["branches"]))
    assert "workflow_dispatch" in triggers


def test_pull_request_builds_only_changed_backend_or_workflow():
    triggers = _workflow()["on"]
    for kind in ("push", "pull_request"):
        assert "backend/**" in triggers[kind]["paths"]
        assert ".github/workflows/backend-image.yml" in triggers[kind]["paths"]


def test_workflow_has_read_only_permissions_and_job_timeout():
    workflow = _workflow()
    assert workflow["permissions"] == {"contents": "read"}
    jobs = workflow["jobs"]
    assert list(jobs) == ["image-verification"]
    assert jobs["image-verification"]["timeout-minutes"] == "30"


def test_ci_builds_the_exact_backend_docker_context():
    steps = _workflow()["jobs"]["image-verification"]["steps"]
    assert any(step.get("uses", "").startswith("actions/checkout@") for step in steps)
    commands = "\n".join(step.get("run", "") for step in steps)
    assert "docker build --pull --file backend/Dockerfile --tag resqnet-backend:ci backend" in commands


def test_ci_verifies_non_root_and_production_factory_without_network():
    steps = _workflow()["jobs"]["image-verification"]["steps"]
    commands = "\n".join(step.get("run", "") for step in steps)
    assert "10001:10001" in commands
    assert "production_auth_app:create_app" in commands
    assert "--network none" in commands
    assert "import production_auth_app" in commands


def test_ci_never_deploys_or_publishes_image_or_uses_secrets():
    workflow = _workflow()
    assert not any(key in workflow["permissions"] for key in ("packages", "deployments", "id-token"))
    steps = workflow["jobs"]["image-verification"]["steps"]
    assert all(not step.get("env") for step in steps)
    commands = "\n".join(step.get("run", "") for step in steps)
    for forbidden in ("docker push", "--push", "--build-arg", "--env-file", "secrets.", "ghcr.io"):
        assert forbidden not in commands
    assert "docker run --rm" in commands


def test_ci_checks_that_local_artifacts_are_not_copied():
    steps = _workflow()["jobs"]["image-verification"]["steps"]
    commands = "\n".join(step.get("run", "") for step in steps)
    for excluded in ('".env"', '".git"', '"venv"', '"tests"', '"tests_postgres"'):
        assert excluded in commands
