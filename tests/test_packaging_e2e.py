"""End-to-end packaging verification: wheel build, contents hygiene, and isolated serving."""
from __future__ import annotations

import json
import os
import subprocess
import sys
import venv
import zipfile
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]


def _venv_python(venv_dir: Path) -> Path:
    win_py = venv_dir / 'Scripts' / 'python.exe'
    return win_py if win_py.exists() else venv_dir / 'bin' / 'python'


def _build_wheel(target_dir: Path) -> Path:
    target_dir.mkdir(parents=True, exist_ok=True)
    subprocess.run(
        [sys.executable, '-m', 'pip', 'wheel', str(REPO_ROOT), '--no-deps', '-w', str(target_dir)],
        check=True,
        capture_output=True,
        text=True,
    )
    wheels = list(target_dir.glob('argus_local-*.whl'))
    assert len(wheels) == 1
    return wheels[0]


def test_wheel_build_contents_and_hygiene(tmp_path: Path) -> None:
    """Built wheel includes schema, license, and frontend assets, and excludes DBs, .desc, and secrets."""
    wheel_path = _build_wheel(tmp_path / 'wheels')
    with zipfile.ZipFile(wheel_path) as archive:
        names = archive.namelist()

    required_exact = {
        'argus/schema/MarketDataFeed.proto',
        'argus/schema/UPSTOX_LICENSE.txt',
        'argus/schema/README.md',
        'argus/schema/MarketDataFeed_pb2.py',
    }
    assert required_exact.issubset(set(names))

    frontend_suffixes = (
        'share/argus/frontend/index.html',
        'share/argus/frontend/style.css',
        'share/argus/frontend/app.js',
    )
    for suffix in frontend_suffixes:
        assert any(name.endswith(suffix) for name in names), f'Missing {suffix} in wheel'

    forbidden_suffixes = ('.sqlite', '.sqlite3', '.db', '.desc', '.env', '.pem', '.key')
    for name in names:
        lower = name.lower()
        assert not lower.endswith(forbidden_suffixes), f'Forbidden artifact in wheel: {name}'
        assert '/.env' not in lower and not lower.startswith('.env'), f'Forbidden env file in wheel: {name}'
        assert 'closure_demo' not in lower and 'argus_demo' not in lower


def test_isolated_wheel_install_serves_frontend_and_schema(tmp_path: Path) -> None:
    """Wheel installed into an isolated prefix imports cleanly and serves /app/ from share/argus/frontend."""
    wheel_path = _build_wheel(tmp_path / 'wheels')
    iso_venv = tmp_path / 'iso_venv'
    # Inherit third-party deps (fastapi, uvicorn, protobuf) offline while keeping argus isolated via --ignore-installed.
    venv.create(iso_venv, system_site_packages=True, with_pip=False)

    subprocess.run(
        [
            sys.executable,
            '-m',
            'pip',
            'install',
            '--no-deps',
            '--no-index',
            '--ignore-installed',
            '--prefix',
            str(iso_venv),
            str(wheel_path),
        ],
        check=True,
        capture_output=True,
        text=True,
    )

    iso_python = _venv_python(iso_venv)
    assert iso_python.exists()

    probe_db = tmp_path / 'isolated_probe.sqlite'
    probe_script = tmp_path / 'probe_installed_wheel.py'
    probe_script.write_text(
        f"""
from importlib import resources
import json
from pathlib import Path
import sys

from fastapi.testclient import TestClient
import argus
from argus.api import create_app

iso_root = Path({str(iso_venv)!r}).resolve()
pkg_path = Path(argus.__file__).resolve()
assert iso_root in pkg_path.parents, f'Expected isolated import, got {{pkg_path}}'
assert Path({str(REPO_ROOT)!r}).resolve() not in pkg_path.parents

frontend_dir = Path(sys.prefix) / 'share' / 'argus' / 'frontend'
assert (frontend_dir / 'index.html').is_file()
assert (frontend_dir / 'style.css').is_file()
assert (frontend_dir / 'app.js').is_file()

schema_files = {{p.name for p in resources.files('argus.schema').iterdir()}}
assert {{'MarketDataFeed.proto', 'UPSTOX_LICENSE.txt', 'README.md', 'MarketDataFeed_pb2.py'}} <= schema_files
assert 'MarketDataFeed.desc' not in schema_files

try:
    import google.protobuf.runtime_version  # noqa: F401
    from argus.schema import MarketDataFeed_pb2 as schema
    msg = schema.FeedResponse(type=schema.live_feed, currentTs=1700000000000)
    wire = msg.SerializeToString()
    parsed = schema.FeedResponse()
    parsed.ParseFromString(wire)
    assert parsed.currentTs == 1700000000000
except ImportError:
    pass

app = create_app(Path({str(probe_db)!r}))
with TestClient(app, base_url='http://127.0.0.1:8000') as client:
    root_resp = client.get('/', follow_redirects=False)
    assert root_resp.status_code in (302, 307)
    assert root_resp.headers['location'] == '/app/'

    app_resp = client.get('/app/')
    assert app_resp.status_code == 200
    assert 'ARGUS' in app_resp.text

    assert client.get('/app/style.css').status_code == 200
    assert client.get('/app/app.js').status_code == 200
    assert client.get('/health').status_code == 200
    assert client.get('/api/v1/system/status').status_code == 200
    assert client.get('/api/v1/providers').status_code == 200
print(json.dumps({{'status': 'ok', 'argus_file': str(pkg_path)}}))
""",
        encoding='utf-8',
    )

    clean_env = {k: v for k, v in os.environ.items() if k.upper() != 'PYTHONPATH'}
    result = subprocess.run(
        [str(iso_python), str(probe_script)],
        cwd=str(tmp_path),
        env=clean_env,
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode == 0, f'Isolated probe failed:\nSTDOUT:\n{result.stdout}\nSTDERR:\n{result.stderr}'
    payload = json.loads(result.stdout.strip().splitlines()[-1])
    assert payload['status'] == 'ok'


def test_seed_demo_creates_isolated_db_and_refuses_overwrite(tmp_path: Path) -> None:
    """seed_demo.py creates a temporary synthetic DB cleanly and refuses to overwrite an existing file."""
    db_path = tmp_path / 'seed_check.sqlite'
    first = subprocess.run(
        [
            sys.executable,
            str(REPO_ROOT / 'scripts' / 'seed_demo.py'),
            '--db',
            str(db_path),
            '--instruments',
            '2',
            '--demonstration-strategy',
        ],
        cwd=str(REPO_ROOT),
        capture_output=True,
        text=True,
        check=True,
    )
    summary = json.loads(first.stdout.strip())
    assert summary['data_mode'] == 'SYNTHETIC'
    assert summary['instruments'] == 2
    assert db_path.exists()

    second = subprocess.run(
        [
            sys.executable,
            str(REPO_ROOT / 'scripts' / 'seed_demo.py'),
            '--db',
            str(db_path),
            '--instruments',
            '2',
        ],
        cwd=str(REPO_ROOT),
        capture_output=True,
        text=True,
        check=False,
    )
    assert second.returncode != 0
    assert 'Refusing to overwrite' in (second.stderr + second.stdout)
