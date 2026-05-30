###history command
$ for i in {1..2}; do history -d -1; done && history -w && history
$ for num in $(history | grep -E "git push|git pull" | awk '{print $1}' | sort -nr); do history -d  $num; done && history
$ for num in $(history | grep -E "checkout|^[[:space:]]*[0-9]+[[:space:]]+ls" | awk '{print $1}' | sort -nr); do history -d  $num; done &&history
# Install missing Google packages
pip install --upgrade google-api-python-client google-auth-httplib2 google-auth-oauthlib

###warning ignore
PYTHONWARNINGS="ignore::langchain.utils.interactive_py.LangChainPendingDeprecationWarning" python3 -m unittest discover tests
terminal.integrated.stickyScroll.enabled
pip install pytest
pip install langgraph
pip install apscheduler

###############gmail api key
1. loging Google Cloud console: https://console.cloud.google.com/
2. select APIs& Services
3. select Credentials
4. oauth client
5. download json file
6. add test user in the client, otherwise throw 403 error

### to get cjm_token.json
$ python xgmail_token.py 
### add more gmail account
update gmail_account_manager.py