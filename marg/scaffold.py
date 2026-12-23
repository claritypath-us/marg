"""Scaffold a self-hosted marg proxy Worker on your own Cloudflare account.

``marg init-worker <dir>`` writes an independent Cloudflare Python Worker
project: the Worker entrypoint shipped with this package, a ``wrangler.toml``,
a ``pyproject.toml`` that installs this exact marg release wheel from GitHub, a
``package.json`` pinning wrangler, a ``.gitignore`` and ``DEPLOY.md``. The new
Worker has its own name, secrets and vault context; nothing is shared with any
other deployment.
"""

from __future__ import annotations

import json
import re
from importlib import resources
from pathlib import Path

from ._version import __version__

REPO_URL = "https://github.com/claritypath-us/marg"
WORKER_NAME = re.compile(r"^[a-z0-9][a-z0-9-]{0,62}$")

WRANGLER_TOML = """name = "{name}"
main = "worker.py"
compatibility_date = "2026-10-01"
compatibility_flags = ["python_workers"]

[vars]
MARG_RUNTIME = "cloud"
# Vault context holding this proxy's provider keys (KEY_OPENAI, KEY_ANTHROPIC, ...).
# Every vault secret is context + key, so this context is yours alone.
MARG_VAULT_CONTEXT = "{name}"
# ALLOWED_ORIGINS = "*"

# Secrets: set each with `npx wrangler secret put <NAME>`, never in [vars].
#   VAULT_URL        URL of your own edgevault vault (scaffold one: `edgevault init-worker`)
#   VAULT_TOKEN      bearer token for that vault
#   MARG_BACKENDS    JSON map of upstream providers, for example
#     {{"openai":{{"base_url":"https://api.openai.com/v1","api_key_secret":"KEY_OPENAI","models":["gpt-4o-mini"]}}}}
#   MARG_AUTH_TOKEN  token every caller must present (recommended)
#   MARG_CONTEXTS    optional per-caller credential contexts (JSON)

[observability]
enabled = true
"""

PYPROJECT_TOML = """[project]
name = "{name}"
version = "0.1.0"
description = "Self-hosted marg LLM routing proxy on Cloudflare Workers"
requires-python = ">=3.12"
dependencies = [
    # Python Workers install pre-built wheels only, so pin the release wheel.
    "marg @ {repo}/releases/download/v{version}/marg-{version}-py3-none-any.whl",
]

[dependency-groups]
dev = ["workers-py"]
"""

GITIGNORE = """# Secrets
.dev.vars
.env
# Tooling
.venv/
python_modules/
node_modules/
.wrangler/
"""

DEPLOY_MD = """# Deploying your own marg proxy ({name})

This Worker is yours alone: its own Cloudflare account, name, secrets and
vault context. It runs marg {version} from {repo}.

1. Have a edgevault vault of your own (`edgevault init-worker`) and add a context
   CSV named `{name}.secrets.csv` with your provider keys, e.g. `KEY_OPENAI`.
2. Install tooling: `uv sync` and `npm install` (pywrangler needs uv 0.13.4 or newer;
   run `uv self update` if `uv --version` is older)
3. Sign in and confirm the account: `npx wrangler login`, `npx wrangler whoami`
4. Set the Worker secrets (see the comments in `wrangler.toml`):
   `npx wrangler secret put VAULT_URL`, `VAULT_TOKEN`, `MARG_BACKENDS`,
   and `MARG_AUTH_TOKEN`
5. Deploy: `uv run pywrangler deploy` (vendors marg and its dependencies,
   then runs wrangler)
6. Check it: `curl https://{name}.<your-subdomain>.workers.dev/health`

To upgrade marg, change the version in the wheel URL in `pyproject.toml` and deploy
again. The Worker bundles marg with FastAPI and pydantic (about 9 MB compressed),
which needs a Workers paid plan; the free plan's size limit is smaller.
"""


def worker_source() -> str:
    """Return the Worker entrypoint shipped with this package.

    Wheels carry it as ``marg/_worker/worker.py``; an editable checkout reads
    the repository's top-level ``worker.py`` instead, so there is one source.

    Returns:
        The Python source of the Worker entrypoint.

    Raises:
        FileNotFoundError: If this installation carries no Worker source.
    """
    packaged = resources.files("marg") / "_worker" / "worker.py"
    if packaged.is_file():
        return packaged.read_text(encoding="utf-8")
    repo_copy = Path(__file__).resolve().parents[1] / "worker.py"
    if repo_copy.is_file():
        return repo_copy.read_text(encoding="utf-8")
    raise FileNotFoundError("marg Worker source not found in this installation")


def scaffold_worker(target: Path, name: str = "marg") -> list[Path]:
    """Write a deployable, independent marg Worker project.

    Args:
        target: Directory to create. It must not exist or must be empty.
        name: Cloudflare Worker name: lowercase letters, digits and hyphens.

    Returns:
        Paths of the files written, in creation order.

    Raises:
        ValueError: If ``name`` is not a valid Worker name.
        FileExistsError: If ``target`` exists and is not empty.
    """
    if not WORKER_NAME.match(name):
        raise ValueError(f"Invalid Worker name {name!r}: use lowercase letters, digits and hyphens")
    target = Path(target)
    if target.exists() and any(target.iterdir()):
        raise FileExistsError(f"{target} is not empty")
    fields = {"name": name, "version": __version__, "repo": REPO_URL}
    package_json = {
        "name": name,
        "private": True,
        "devDependencies": {"wrangler": "^4.0.0"},
    }
    files = {
        "wrangler.toml": WRANGLER_TOML.format(**fields),
        "pyproject.toml": PYPROJECT_TOML.format(**fields),
        "package.json": json.dumps(package_json, indent=2) + "\n",
        ".gitignore": GITIGNORE,
        "DEPLOY.md": DEPLOY_MD.format(**fields),
        "worker.py": worker_source(),
    }
    written: list[Path] = []
    for relative, text in files.items():
        path = target / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
        written.append(path)
    return written
