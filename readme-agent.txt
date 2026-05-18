# Install missing Google packages
pip install --upgrade google-api-python-client google-auth-httplib2 google-auth-oauthlib
pip install pytest
###warning ignore
PYTHONWARNINGS="ignore::langchain.utils.interactive_py.LangChainPendingDeprecationWarning" python3 -m unittest discover tests
terminal.integrated.stickyScroll.enabled

pip install langgraph
