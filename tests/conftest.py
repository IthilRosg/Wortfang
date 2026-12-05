"""Shared test helpers."""
import os
import time
import tkinter as tk

import pytest


def make_tk(factory=tk.Tk, attempts=4):
    """Create a Tk root (or anything that makes one). On this machine Tcl now and then fails to read its own library
    files for a moment (seen only under pytest, never in a plain loop), so retry before giving up. Without a display
    the test is skipped locally, but fails when CI is set, so a broken UI can never hide behind a silent skip."""
    error = None
    for i in range(attempts):
        try:
            return factory()
        except tk.TclError as e:
            error = e
            time.sleep(0.3 * (i + 1))
    if os.environ.get("CI"):
        pytest.fail(f"Tk could not start: {error}")
    pytest.skip(f"no display: {error}")
