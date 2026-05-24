python -c "
from config.settings import Settings
from agents.gmail_agent import GmailAgent
from agents.expenses_agent import ExpensesAgent
from agents.gmail_unified_agent import UnifiedGmailAgent
from utils.llm_utils import LLMClient
import logging

logging.basicConfig(level=logging.INFO)

settings = Settings()
llm = LLMClient(settings)
gmail = GmailAgent(settings, llm)
expenses = ExpensesAgent(settings, llm)
unified = UnifiedGmailAgent(settings, gmail, expenses, llm)

result = unified.run()
print(f'\nResult: {result}')
"