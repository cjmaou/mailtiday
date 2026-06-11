cd /home/john/myrepo/ai_agent/scripts

python3 << 'EOF'
import secrets
import base64

# Generate a secure random key
recovery_key = base64.urlsafe_b64encode(secrets.token_bytes(32)).decode()
print("=" * 60)
print("SAVE THIS RECOVERY KEY IN YOUR PASSWORD MANAGER")
print("=" * 60)
print()
print(recovery_key)
print()
print("=" * 60)
print("You will need this key to recover prompts on any machine")
print("=" * 60)
EOF