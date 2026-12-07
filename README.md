<div align="center">
<img src="src/edition_tools/data/templates/logo.svg" role="img" width="200" alt="Classiques Libres Logo"/>
<br>

[![license][badge-license]][link-license] [![OS][badge-platforms]][link-website]
<br>
[![python][badge-python]][link-python] [![uv][badge-uv]][link-uv] [![ruff][badge-ruff]][link-ruff] [![pytest][badge-pytest]][link-pytest] [![pyscn][badge-pyscn]][link-pytest]
</div>

# Classiques Libres Edition Tools (CLET)

A collection of tools Classiques Libres uses to produce its ebooks, including basic setup of ebooks, text processing, and build tools.

## Using toolset

The project is built and run with UV.

To run:
```bash
uv run clet -h
```

The edition process generally includes the following steps, in order:

1. create-draft
2. split-file
3. clean
4. typogrify
5. interactive-replace
6. find-unusual-characters
7. semanticate
8. build-title
9. build-manifest
10. build-spine
11. build-toc
12. lint
13. build

## Running tests and code checks

To format and lint:
```bash
uv run ruff format
uv run ruff check
```

To type-check:
```bash
uv run pyright
```

To run the tests:
```bash
uv run pytest -n auto
```

[badge-license]: https://img.shields.io/github/license/Classiques-Libres/edition-tools?color=blue
[badge-platforms]: https://img.shields.io/badge/platforms-macOS%2C%20Windows%2C%20Linux-green
[badge-python]: https://img.shields.io/badge/python-3-3670A0?logo=python&logoColor=ffdd54
[badge-uv]: https://img.shields.io/badge/built%20with-uv-green
[badge-ruff]: https://img.shields.io/endpoint?url=https://raw.githubusercontent.com/astral-sh/ruff/main/assets/badge/v2.json  
[badge-pytest]: https://img.shields.io/badge/pytest-1670%20passed-1baf7a
[badge-pyscn]: https://img.shields.io/badge/pyscn-A-brightgreen

[link-license]: https://github.com/Classiques-Libres/edition-tools?tab=GPL-3.0-1-ov-file
[link-website]: https://github.com/Classiques-Libres/edition-tools
[link-python]: https://www.python.org/
[link-uv]: https://github.com/astral-sh/uv
[link-ruff]: https://github.com/astral-sh/ruff
[link-pytest]: https://github.com/pytest-dev/pytest
[link-pyscn]: https://github.com/ludo-technologies/pyscn
