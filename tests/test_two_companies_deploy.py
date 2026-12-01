"""The two-company Docker kit (deploy/two-companies): one PostgreSQL, one app
container per company, Caddy in front.

What it promises, kept here: each company has its own database login and its
own secrets, none of which may start empty; only Caddy is published to the
internet; the app trusts forwarded headers from Caddy's fixed address only;
the kit's .env, certificates and dumps stay out of git and out of the image;
and setup.sh never replaces an existing .env, whose secrets decrypt the books.
"""

import os
import shutil
import subprocess
from pathlib import Path

import pytest

yaml = pytest.importorskip("yaml")

ROOT = Path(__file__).resolve().parents[1]
KIT = ROOT / "deploy" / "two-companies"
COMPANIES = {"slowbooks-us": "US", "slowbooks-uae": "UAE"}


def _compose():
    return yaml.safe_load((KIT / "compose.yml").read_text(encoding="utf-8"))


def _env(service):
    return _compose()["services"][service]["environment"]


def test_the_compose_file_parses_with_every_service():
    services = _compose()["services"]
    assert set(services) == {"postgres", "db-init", "caddy", *COMPANIES}


@pytest.mark.parametrize("service,key", COMPANIES.items())
def test_each_company_has_its_own_login_and_required_secrets(service, key):
    env = _env(service)
    url = env["DATABASE_URL"]
    assert f"${{{key}_DB_USER" in url and f"${{{key}_DB_PASSWORD}}" in url
    assert f"${{{key}_DB_NAME" in url
    assert url.endswith("?sslmode=require")
    for name in ("PAYROLL_ENCRYPTION_SECRET", "SESSION_SECRET_KEY"):
        assert env[name].startswith(f"${{{key}_{name}:?"), (name, env[name])
    assert env["CORS_ALLOW_ORIGINS"].startswith(f"https://${{{key}_DOMAIN:?")
    assert env["APP_DEBUG"] == "false" and env["FORCE_HTTPS"] == "true"


def test_the_companies_share_no_secret_or_volume():
    us, uae = (_compose()["services"][s] for s in COMPANIES)
    for name in ("DATABASE_URL", "PAYROLL_ENCRYPTION_SECRET", "SESSION_SECRET_KEY"):
        assert us["environment"][name] != uae["environment"][name], name
    assert not set(us["volumes"]) & set(uae["volumes"])


def test_db_init_makes_a_login_per_company():
    env = _env("db-init")
    assert env["COMPANIES"].split() == ["us", "uae"]
    for key in ("US", "UAE"):
        assert env[f"{key}_DB_PASSWORD"].startswith(f"${{{key}_DB_PASSWORD:?")
    script = (KIT / "db-init.sh").read_text(encoding="utf-8")
    # the other company's login is refused at the door
    assert "REVOKE ALL ON DATABASE %I FROM PUBLIC" in script
    assert "NOSUPERUSER NOCREATEDB NOCREATEROLE" in script


def test_only_caddy_is_published_and_the_app_trusts_only_caddy():
    services = _compose()["services"]
    published = {name for name, s in services.items() if s.get("ports")}
    assert published == {"caddy"}
    caddy_ip = services["caddy"]["networks"]["books"]["ipv4_address"]
    for service in COMPANIES:
        assert _env(service)["FORWARDED_ALLOW_IPS"] == caddy_ip
        assert _env(service)["APP_WORKERS"] == "1"


def test_caddy_routes_each_domain_to_its_own_company():
    caddyfile = (KIT / "Caddyfile").read_text(encoding="utf-8")
    assert (
        "{$US_DOMAIN} {" in caddyfile and "reverse_proxy slowbooks-us:3001" in caddyfile
    )
    assert (
        "{$UAE_DOMAIN} {" in caddyfile
        and "reverse_proxy slowbooks-uae:3001" in caddyfile
    )


def test_secrets_stay_out_of_git_and_out_of_the_image():
    ignored = (KIT / ".gitignore").read_text(encoding="utf-8").split()
    assert {".env", "certs/", "backups/"} <= set(ignored)
    dockerignore = (ROOT / ".dockerignore").read_text(encoding="utf-8").splitlines()
    assert "deploy/" in dockerignore


@pytest.mark.parametrize(
    "script,shell", [("setup.sh", "bash"), ("backup.sh", "bash"), ("db-init.sh", "sh")]
)
def test_the_scripts_parse(script, shell):
    if not shutil.which(shell):
        pytest.skip(f"no {shell}")
    subprocess.run([shell, "-n", str(KIT / script)], check=True)


@pytest.mark.skipif(
    not shutil.which("bash") or not shutil.which("openssl"),
    reason="needs bash and openssl",
)
def test_setup_writes_fresh_secrets_once_and_never_overwrites(tmp_path):
    kit = tmp_path / "kit"
    shutil.copytree(KIT, kit, ignore=shutil.ignore_patterns(".env", "certs", "backups"))
    run = lambda *args: subprocess.run(  # noqa: E731
        ["bash", str(kit / "setup.sh"), *args], capture_output=True, text=True, cwd=kit
    )

    assert run().returncode == 2  # no domains, no .env: usage

    first = run("us.example.test", "uae.example.test")
    assert first.returncode == 0, first.stderr
    env_file = kit / ".env"
    written = env_file.read_text()
    assert oct(env_file.stat().st_mode & 0o777) == "0o600"
    values = dict(
        line.split("=", 1)
        for line in written.splitlines()
        if line and not line.startswith("#")
    )
    assert values["US_DOMAIN"] == "us.example.test"
    assert values["UAE_DOMAIN"] == "uae.example.test"
    secrets = [
        values[k]
        for k in values
        if k.endswith(("_PASSWORD", "_ENCRYPTION_SECRET", "_SESSION_SECRET_KEY"))
    ]
    assert len(secrets) == 7 and all(len(s) >= 32 for s in secrets)
    assert len(set(secrets)) == len(secrets)  # nothing reused between companies
    assert (kit / "certs/postgres/server.key").exists()
    if os.name == "posix":
        assert (
            oct((kit / "certs/postgres/server.key").stat().st_mode & 0o777) == "0o600"
        )

    again = run("other.example.test", "else.example.test")
    assert again.returncode == 0
    assert env_file.read_text() == written
    assert "leaving it as it is" in again.stdout
