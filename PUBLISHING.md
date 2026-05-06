# Publishing

This repository uses CircleCI for tests and PyPI publishing. Depot CI workflows
are still present in `.depot/workflows`.

## CI

CircleCI runs `.circleci/config.yml` on pushes to `main` and tags. It installs
the package and runs the Python test suite.

## PyPI

CircleCI publishes releases to PyPI with a PyPI API token.

Configure this CircleCI environment variable:

```txt
PYPI_API_TOKEN
```

Use a project-scoped token after the first release exists. For the first
release, PyPI may require an account-scoped token because the `byteship` project
does not exist yet.

The repository was bootstrapped with a `v0.1.0` tag before CircleCI publishing
was enabled.

For future releases, bump the version in `pyproject.toml` and
`src/byteship/__init__.py`, then publish by pushing a matching tag:

```sh
git tag v0.1.1
git push origin v0.1.1
```
