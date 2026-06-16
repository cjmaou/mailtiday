# notes/__init__.py
"""
Notes package.

Layout
------
notes/
  notes_agent.py  — NotesAgent: summarises notes from input/notes/

Moved from agents/
  agents/notes_agent.py → notes/notes_agent.py  (unchanged)
"""

from .notes_agent import NotesAgent

__all__ = ["NotesAgent"]
