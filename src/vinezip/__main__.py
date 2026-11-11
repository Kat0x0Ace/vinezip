"""Allows `python -m vinezip ...` as a fallback when the `vinezip` command isn't on PATH."""
import sys

from .cli import main

sys.exit(main())
