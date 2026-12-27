# Contributing to rlaif

Contributions, issues, and PRs are welcome.

## Dev setup

```bash
git clone https://github.com/a9lim/rlaif
cd rlaif
python -m pip install -e ".[dev]"
```

## Checks

```bash
python -m pytest
ruff check .
ruff format --check .
pyright src/rlaif/
```

## Releases

Don't bump `__version__` in `src/rlaif/__init__.py` in normal PRs: pushing a new version to `main` triggers `.github/workflows/release.yml`, which builds, publishes to PyPI, and creates a GitHub release.
