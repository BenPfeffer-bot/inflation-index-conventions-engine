# Release checklist (v0.1.0)

Steps the maintainer does by hand. The names below are the ones `.github/workflows/release.yml` expects.

## 1. PyPI and TestPyPI: trusted publishers

The project `iice` does not exist yet on either index, so add a **pending publisher**
(Account settings → Publishing → Add a new pending publisher → GitHub) on each site:

| Field | test.pypi.org | pypi.org |
|---|---|---|
| PyPI project name | `iice` | `iice` |
| Owner | `BenPfeffer-bot` | `BenPfeffer-bot` |
| Repository name | `inflation-index-conventions-engine` | `inflation-index-conventions-engine` |
| Workflow name | `release.yml` | `release.yml` |
| Environment name | `testpypi` | `pypi` |

## 2. GitHub environments

In Settings → Environments, create `testpypi` and `pypi`. These names must match exactly, because
the publish jobs run in them and the trusted publishers check them. A required reviewer on `pypi`
is optional, and it adds a manual gate before the PyPI upload.

## 3. Order

1. Push `chore/release-v0.1.0-final`, open the pull request and wait for CI to pass.
2. Merge into `main`.
3. Actions → Release → Run workflow on `main` with `target = testpypi`. This builds the sdist and the
   wheels on the 5 runners, tests them, then uploads them to TestPyPI. The upload uses
   `skip-existing`, and TestPyPI never accepts the same version twice: if this upload has to be
   fixed, the version must be bumped.
4. Check the install from TestPyPI in a fresh virtualenv (the dependencies come from PyPI):
   ```
   python -m venv /tmp/iice-check && . /tmp/iice-check/bin/activate
   pip install --index-url https://test.pypi.org/simple/ --extra-index-url https://pypi.org/simple/ iice==0.1.0
   IICE_DATA_DIR=/tmp/iice-data iice fetch all
   IICE_DATA_DIR=/tmp/iice-data iice verify-golden
   IICE_DATA_DIR=/tmp/iice-data iice status
   ```
5. Commit the release date on `main`, through a pull request:
   - `CHANGELOG.md`: `## [0.1.0] - unreleased` → `## [0.1.0] - YYYY-MM-DD`.
   - `README.md`: replace `Status: v0.1.0 is in preparation.` with the released status, and
     `pip install .` with `pip install iice`. The README is the PyPI page, so this change must be in
     the commit that is tagged.
6. Tag that merge commit and push the tag: `git tag v0.1.0 && git push origin v0.1.0`. The tag must
   equal `v` + the version in `pyproject.toml`, otherwise `release.yml` stops before building. The
   `pypi` job then uploads to PyPI.
7. Optional: `gh release create v0.1.0`, with the notes of the CHANGELOG section. `release.yml`
   creates no GitHub release.
