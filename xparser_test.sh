
python -c "
from config.settings import Settings
from agents.credit_card_agent import CreditCardAgent
from utils.llm_utils import LLMClient

settings = Settings()
llm = LLMClient(settings)
agent = CreditCardAgent(settings, llm)

# Clean existing CSV files
result = agent.clean_existing_csv()
print(result)
"