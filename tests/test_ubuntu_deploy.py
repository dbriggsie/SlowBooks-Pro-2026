"""The Ubuntu kit (deploy/ubuntu): two companies on one server with no
Docker, run by systemd. What it promises, kept here: each company runs as its
own instance with its own settings file and may write only to its own data
folder; the program is read-only to it; the scripts parse; the installer never
replaces a settings file (its secrets decrypt the books) and keeps them out of
reach of anyone but root and the service.
"""

import shutil
import subprocess
from pathlib import Path

import pytest

KIT = Path(__file__).resolve().parents[1] / "deploy" / "ubuntu"
UNIT = (KIT / "slowbooks@.service").read_text(encoding="utf-8")
INSTALL = (KIT / "install.sh").read_text(encoding="utf-8")


def test_each_company_is_its_own_instance():
    assert "EnvironmentFile=/etc/slowbooks/%i.env" in UNIT
    assert "ReadWritePaths=/var/lib/slowbooks/%i" in UNIT
    assert "User=slowbooks" in UNIT


def test_the_program_is_read_only_to_the_service():
    for line in ("ProtectSystem=strict", "NoNewPrivileges=yes", "PrivateTmp=yes"):
        assert line in UNIT, line
    assert 'chown -R root:root "$APP"' in INSTALL


def test_each_start_brings_the_database_up_to_date():
    assert "ExecStartPre=/opt/slowbooks/venv/bin/alembic upgrade head" in UNIT
    assert (
        "ExecStartPre=/opt/slowbooks/venv/bin/python scripts/seed_database.py" in UNIT
    )


def test_the_app_listens_on_loopback_behind_caddy():
    assert "APP_HOST=127.0.0.1" in INSTALL
    assert "FORWARDED_ALLOW_IPS=127.0.0.1" in INSTALL
    assert "reverse_proxy 127.0.0.1:3001" in INSTALL
    assert "reverse_proxy 127.0.0.1:3002" in INSTALL


def test_a_settings_file_is_never_replaced_and_is_kept_private():
    assert 'if [ -e "$file" ]; then' in INSTALL and "kept as it is" in INSTALL
    assert 'chmod 640 "$file"' in INSTALL and 'chown root:slowbooks "$file"' in INSTALL
    # the tighter umask is the secrets file's alone (a subshell): it once made
    # /var/lib/slowbooks unreadable to the service, which then could not start
    assert "( umask 027" in INSTALL
    assert 'chmod 750 "$DATA"' in INSTALL


def test_each_company_s_database_refuses_the_others_login():
    assert "REVOKE ALL ON DATABASE %I FROM PUBLIC" in INSTALL
    assert "?sslmode=require" in INSTALL


@pytest.mark.parametrize("script", ["install.sh", "update.sh", "backup.sh"])
def test_the_scripts_parse(script):
    if not shutil.which("bash"):
        pytest.skip("no bash")
    subprocess.run(["bash", "-n", str(KIT / script)], check=True)
