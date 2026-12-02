# Classiques Libres Tools

A collection of tools Classiques Libres uses to produce its ebooks, including basic setup of ebooks, text processing, and build tools.

# Building toolset

The project is built and run with UV.

To build and run:
```bash
uv run classiques-libres-tools -h
```

To format and lint:
```bash
uv run ruff format
uv run ruff check
```

To run the tests:
```bash
uv run pytest -n auto
```
