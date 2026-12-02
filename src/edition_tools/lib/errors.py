# Copyright (C) 2026 Classiques Libres.
# This file is part of the Classiques Libres Toolbox project.
# (https://github.com/Classiques-Libres/tools).
# SPDX-License-Identifier: GPL-3.0-only
"""Exception types raised by the draft-building library."""


class DraftBuilderError(Exception):
    """Raised on any unrecoverable draft-building failure; message is user-facing."""


class ReportedError(DraftBuilderError):
    """Raised after the messages were logged; the command exits 1 silently."""


class ImporterError(DraftBuilderError):
    """Raised by the HTTP client and the Gutenberg/Wikibooks importers."""


class UnsupportedSourceError(DraftBuilderError):
    """Raised for an unrecognised or disallowed source URL scheme or host."""


class SplitFileError(DraftBuilderError):
    """Raised by the chapter splitter; message is the translated, user-facing text."""


class CleanError(DraftBuilderError):
    """Raised by the cleaner; message is the translated, user-facing text."""


class InteractiveReplaceError(DraftBuilderError):
    """Raised by interactive-replace; message is the translated, user-facing text."""


class SemanticateError(DraftBuilderError):
    """Raised by semanticate; message is the translated, user-facing text."""


class BuildError(DraftBuilderError):
    """Raised by the build generators and Project loader; message is user-facing."""
