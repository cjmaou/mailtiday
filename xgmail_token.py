from google_auth_oauthlib.flow import InstalledAppFlow

# Using the exact same scope your GmailAgent uses
SCOPES = ['https://www.googleapis.com/auth/gmail.modify']

##gmail account
#gaccount = "nych"  # Change this to the account name you want to authenticate
gaccount = "cjm"  # Change this to the account name you want to authenticate
flow = InstalledAppFlow.from_client_secrets_file(
    f'/home/john/myrepo/ai_agent/.credentials/{gaccount}_secret.json', SCOPES
)

# This will open your default desktop browser automatically
#creds = flow.run_local_server(port=0)
# Change port=0 to port=8080
creds = flow.run_local_server(port=8080)



# Save it directly as the modern JSON format
with open(f'/home/john/myrepo/ai_agent/.credentials/{gaccount}_token.json', 'w') as f:
    f.write(creds.to_json())

print(f"Success! Copy '{gaccount}_token.json' to your server's .credentials/ folder.")