# Publishing

This repository uses Depot CI workflows in `.depot/workflows`.

## CI

Depot CI runs `.depot/workflows/ci.yml` on pushes to `main`, pull requests, and
manual dispatch. It tests Python 3.9 through 3.13 and checks package artifacts.

## PyPI

Depot CI is not currently one of PyPI's Trusted Publishing providers, so the
release workflow publishes with a PyPI API token.

Configure this Depot CI secret:

```txt
PYPI_API_TOKEN
```

Use a project-scoped token after the first release exists. For the first
release, PyPI may require an account-scoped token because the `byteship` project
does not exist yet.

The repository was bootstrapped with a `v0.1.0` tag before Depot CI was moved
into `.depot/workflows`. For the initial PyPI upload, run the `release.yml`
workflow with manual dispatch after configuring `PYPI_API_TOKEN`.

For future releases, bump the version in `pyproject.toml` and
`src/byteship/__init__.py`, then publish by pushing a matching tag:

```sh
git tag v0.1.1
git push origin v0.1.1
```

The `.depot/workflows/release.yml` workflow also supports manual dispatch.
