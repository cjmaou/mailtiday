# expenses/__init__.py
"""
Expenses package.

Layout
------
expenses/
  expenses_agent.py  — ExpensesAgent: processes receipts, writes monthly CSVs

Moved from agents/
  agents/expenses_agent.py → expenses/expenses_agent.py  (unchanged)
"""

from .expenses_agent import ExpensesAgent

__all__ = ["ExpensesAgent"]
