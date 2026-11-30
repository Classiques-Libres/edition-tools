# Copyright (C) 2026 Classiques Libres.
# This file is part of the Classiques Libres Toolbox project.
# (https://github.com/Classiques-Libres/tools).
# SPDX-License-Identifier: GPL-3.0-only
"""Tests for the draft-building error hierarchy."""

import pytest

from classiques_libres_tools.lib.errors import (
    DraftBuilderError,
    ImporterError,
    UnsupportedSourceError,
)


@pytest.mark.parametrize("exc", [ImporterError, UnsupportedSourceError])
def test_errors_derive_from_draft_builder_error(exc: type[Exception]) -> None:
    """Every library error is catchable as a DraftBuilderError."""
    with pytest.raises(DraftBuilderError, match="boom"):
        raise exc("boom")
