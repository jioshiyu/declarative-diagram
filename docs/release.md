# Release checklist

> Current published release: `0.1.0a0` (tag `v0.1.0a0`).
> Pre-release install: `pip install --pre declarative-diagram`.

This repository is prepared for a **tag-driven** release. Publishing is done
from GitHub Actions with PyPI Trusted Publishing; no API token is stored in
the repository.

## One-time setup

1. Create the public GitHub repository (suggested: `jioshiyu/declarative-diagram`).
2. Push this repository's `main` branch.
3. On PyPI, add a Trusted Publisher:
   - owner: `jioshiyu`
   - repository: `declarative-diagram`
   - workflow: `release.yml`
   - environment: `pypi`
4. Ensure the GitHub environment `pypi` exists (Settings → Environments).

The release workflow uses:

```yaml
permissions:
  id-token: write
  contents: read
```

No PyPI password or token is needed.

## Version

`pyproject.toml` and `src/diagram_kit/__init__.py` must carry the same
`X.Y.Z` version. For an alpha, use a PEP 440 version such as `0.1.0a1`.

```bash
# edit pyproject.toml and src/diagram_kit/__init__.py
python -m pip install -e .   # refresh local metadata
python -m diagram_kit --version
```

## Preflight

```bash
cd D:/Projects/declarative-diagram
python -m pip install -e ".[dev]"
npm ci
python -m diagram_kit doctor
python -m pytest -q
python -m ruff check src tests
python -m pip wheel . --no-deps -w dist
```

Byte-level SVG goldens are pinned to Windows FreeType. Linux runs the same
suite but skips the strict golden comparison.

Check that the wheel contains:

- `diagram_kit/elk_runner.js`
- `LICENSE`
- `NOTICE`
- the `ddiag` entry point

## Tag and publish

```bash
git tag -a v0.1.0a0 -m "declarative-diagram 0.1.0a0"
git push origin main
git push origin v0.1.0a0
```

The tag starts `.github/workflows/release.yml`; the `publish` job uses
`pypa/gh-action-pypi-publish@release/v1` and OIDC.

## After publishing

- Verify `pip install declarative-diagram==0.1.0a0` in a clean environment.
- Run `ddiag doctor` and `ddiag render examples/basic/flow.yaml`.
- Create a GitHub release with the wheel and sdist attached.
- Do not reuse a version number; bump before retrying a failed upload.

## Rollback

- PyPI releases are immutable. Yank the bad version in PyPI and publish a
  patch version.
- GitHub tags can be deleted only if the release was not published; prefer a
  new patch tag.

## What is intentionally not automated

- Creating the GitHub repository.
- PyPI project creation / trusted-publisher setup.
- Credentials. No token or password belongs in git.
