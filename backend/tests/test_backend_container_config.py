"""Static safeguards for RESQNET's production backend container image.

These tests deliberately do not need Docker, a network, or a real database.
A successful container build and HTTPS staging validation are separate checks.
"""

from pathlib import Path


BACKEND = Path(__file__).resolve().parents[1]
DOCKERFILE = BACKEND / "Dockerfile"
IGNORE_FILE = BACKEND / ".dockerignore"


def test_container_files_exist():
    assert DOCKERFILE.is_file()
    assert IGNORE_FILE.is_file()


def test_build_context_is_deny_by_default_with_explicit_source_allowlist():
    entries = [line.strip() for line in IGNORE_FILE.read_text().splitlines() if line.strip() and not line.startswith("#")]
    assert entries[0] == "**"
    assert set(entries[1:]) == {
        "!requirements.txt", "!alembic.ini", "!*.py",
        "!migrations/", "!migrations/**", "!data/", "!data/*.geojson",
    }


def test_app_image_runs_as_non_root():
    contents = DOCKERFILE.read_text()
    assert "USER 10001:10001" in contents
    assert "--chown=10001:10001" in contents


def test_image_uses_only_guarded_production_factory():
    contents = DOCKERFILE.read_text()
    cmd = next(line for line in contents.splitlines() if line.startswith("CMD ["))
    assert '"production_auth_app:create_app"' in cmd
    assert '"--factory"' in cmd
    assert '"--no-access-log"' in cmd
    assert '"--reload"' not in cmd
    assert '"development_auth_app:create_app"' not in cmd
    assert '"local_auth_app:create_app"' not in cmd


def test_no_build_time_credentials_or_development_database():
    contents = DOCKERFILE.read_text()
    commands = [line.strip() for line in contents.splitlines() if not line.lstrip().startswith("#")]
    assert not any(line.startswith("ARG ") for line in commands)
    assert not any("DATABASE_URL=" in line for line in commands)
    assert not any("RESQNET_CSRF_HMAC_KEY=" in line for line in commands)
    assert not any("RESQNET_RATE_LIMIT_HMAC_KEY=" in line for line in commands)
    assert not any("COPY .env" in line for line in commands)


def test_container_has_database_ready_healthcheck():
    contents = DOCKERFILE.read_text()
    assert "HEALTHCHECK" in contents
    assert "127.0.0.1:8000/ready" in contents


def test_required_deployment_files_are_in_source_tree():
    assert (BACKEND / "requirements.txt").is_file()
    assert (BACKEND / "production_auth_app.py").is_file()
    assert (BACKEND / "migrations" / "env.py").is_file()
    assert (BACKEND / "data" / "faridabad_warehouses.geojson").is_file()
