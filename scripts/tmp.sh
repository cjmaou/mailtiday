cd /home/john/myrepo/ai_agent/agents

# Add error handler to telegram_agent.py
cat >> /tmp/add_error_handler.py << 'EOF'
import re

with open('telegram_agent.py', 'r') as f:
    content = f.read()

# Add error handler method if not exists
if 'async def _error_handler' not in content:
    # Find the setup_handlers method and add error handler
    error_handler_method = '''
    async def _error_handler(self, update: Update, context: ContextTypes.DEFAULT_TYPE):
        """Log errors without crashing the bot."""
        error = context.error
        if isinstance(error, (NetworkError, TimedOut, ConnectionError)):
            logger.warning(f"Network error in Telegram bot: {error}")
        else:
            logger.error(f"Telegram bot error: {error}", exc_info=error)
        return True
'''
    
    # Add after setup_handlers or at the end of the class
    content = content.replace('class TelegramAgent:', 'class TelegramAgent:\n' + error_handler_method)
    
    # Register the error handler in setup_handlers
    content = content.replace(
        'self.setup_handlers()',
        'self.setup_handlers()\n        self.application.add_error_handler(self._error_handler)'
    )

with open('telegram_agent.py', 'w') as f:
    f.write(content)
print("✅ Added error handler to telegram_agent.py")
EOF

python /tmp/add_error_handler.py