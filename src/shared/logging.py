"""Shared logging helper placeholder for WS1.

Keeps configuration minimal for backward compatibility without altering existing setup.
"""

from __future__ import annotations

import logging


def get_logger(name: str) -> logging.Logger:
    """Return a logger by name using the application's existing logging config."""
    return logging.getLogger(name)

