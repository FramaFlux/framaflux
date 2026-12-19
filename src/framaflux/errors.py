"""Shared exception type for user-facing FramaFlux errors."""

from __future__ import annotations


class FramaFluxError(Exception):
    """An expected, explainable failure (missing file, bad input, failed render)."""
