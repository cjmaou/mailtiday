# ai_agent/agents/telegram_agent.py - Fixed version with NO markdown
import logging
from telegram import Update, InlineKeyboardButton, InlineKeyboardMarkup
from telegram.ext import Application, MessageHandler, filters, ContextTypes, CallbackQueryHandler

logger = logging.getLogger(__name__)

class TelegramAgent:
    """Telegram bot agent for receiving commands and sending results"""
    
    def __init__(self, settings, master_agent):
        self.settings = settings
        self.master_agent = master_agent
        
        # Create application
        self.application = Application.builder().token(self.settings.telegram_token).build()
        
        # Setup handlers
        self.setup_handlers()
        
        logger.info("TelegramAgent initialized successfully.")
    
    def setup_handlers(self):
        """Register the universal handler for all messages"""
        # Register a single handler for all text messages (both commands and regular text)
        self.application.add_handler(
            MessageHandler(filters.TEXT & ~filters.COMMAND, self.universal_handler)
        )
        
        # Also handle commands (messages starting with /)
        self.application.add_handler(
            MessageHandler(filters.COMMAND, self.universal_handler)
        )
        
        logger.info("Universal handler registered for all messages")
    
    async def universal_handler(self, update: Update, context: ContextTypes.DEFAULT_TYPE):
        """Central gateway for all interactions - handles both commands and text"""
        user_text = update.message.text.strip()
        logger.info(f"Telegram received: {user_text}")
        
        # Remove the leading slash if it's a command
        if user_text.startswith('/'):
            command = user_text[1:].lower()  # Remove the / and convert to lowercase
        else:
            command = user_text.lower()
        
        # Handle help command
        if command in ['help', 'start']:
            await self.show_help(update)
            return
        
        # Handle status command
        if command == 'status':
            await self.show_status(update)
            return
        
        # Process the command through master agent
        await update.message.reply_text(f"🔄 Processing: {command}...")
        
        try:
            # Execute the command
            result = self.master_agent.execute(command)
            
            # Format and send response (plain text, no markdown)
            response = self._format_response(result, command)
            await update.message.reply_text(response)
            
        except Exception as e:
            logger.error(f"Error processing command '{command}': {e}")
            await update.message.reply_text(f"❌ Error: {str(e)}")
    
    async def show_help(self, update: Update):
        """Show available commands with clickable buttons (plain text only)"""
        
        # Create inline keyboard with command buttons
        keyboard = [
            [
                InlineKeyboardButton("📧 Process Emails", callback_data="cmd_process_emails"),
                InlineKeyboardButton("📝 Process Notes", callback_data="cmd_process_notes"),
            ],
            [
                InlineKeyboardButton("🧾 Process Receipts", callback_data="cmd_process_receipts"),
                InlineKeyboardButton("💰 Expense Summary", callback_data="cmd_expense_summary"),
            ],
            [
                InlineKeyboardButton("📊 Status", callback_data="cmd_status"),
            ]
        ]
        
        reply_markup = InlineKeyboardMarkup(keyboard)
        
        help_text = (
            "🤖 AI Agent Commands\n\n"
            "Click any button below to execute a command:\n\n"
            "Or type commands manually:\n"
            "/process_emails - Check Gmail\n"
            "/process_notes - Process notes folder\n"
            "/process_receipts - Process receipts\n"
            "/expense_summary - Get expense summary\n"
            "/status - Check agent status\n"
            "/help - Show this help"
        )
        
        await update.message.reply_text(help_text, reply_markup=reply_markup)
        
        # Add callback handler for buttons
        self.application.add_handler(CallbackQueryHandler(self.button_callback))
    
    async def button_callback(self, update: Update, context: ContextTypes.DEFAULT_TYPE):
        """Handle button clicks"""
        query = update.callback_query
        await query.answer()  # Acknowledge the button click
        
        command = query.data.replace("cmd_", "")
        
        # Map button commands to actual commands
        command_map = {
            "process_emails": "process_emails",
            "process_notes": "process_notes", 
            "process_receipts": "process_receipts",
            "expense_summary": "expense_summary",
            "status": "status",
        }
        
        cmd = command_map.get(command, command)
        
        if cmd == "status":
            await self.show_status_callback(query)
        else:
            # Process the command
            await query.edit_message_text(f"🔄 Processing: {cmd}...")
            
            try:
                result = self.master_agent.execute(cmd)
                response = self._format_response(result, cmd)
                await query.edit_message_text(response)
            except Exception as e:
                logger.error(f"Error processing command '{cmd}': {e}")
                await query.edit_message_text(f"❌ Error: {str(e)}")
    
    async def show_status_callback(self, query):
        """Show status as callback response (plain text)"""
        try:
            status = self.master_agent.get_status()
            
            status_msg = (
                "🤖 AI AGENT STATUS\n"
                "=" * 30 + "\n\n"
                f"LLM: {self.settings.llm_host}:{self.settings.llm_port}\n"
                f"Notes folder: {self.settings.notes_input_dir}\n"
                f"Receipts folder: {self.settings.receipts_dir}\n"
                f"Output folder: {self.settings.notes_output_dir}\n\n"
                "AGENTS:\n"
                f"  • Gmail: {'✅ Active' if status['agents'].get('gmail') else '❌ Disabled'}\n"
                f"  • Notes: {'✅ Active' if status['agents'].get('notes') else '❌ Disabled'}\n"
                f"  • Expenses: {'✅ Active' if status['agents'].get('expenses') else '❌ Disabled'}\n\n"
                f"Commands processed: {status['history_count']}\n"
                f"Last command: {status.get('last_command', 'None')}\n"
                f"Last status: {status.get('last_status', 'None')}"
            )
            await query.edit_message_text(status_msg)
            
        except Exception as e:
            logger.error(f"Error showing status: {e}")
            await query.edit_message_text(f"❌ Error getting status: {str(e)}")
    
    async def show_status(self, update: Update):
        """Show agent status (plain text, no markdown)"""
        try:
            status = self.master_agent.get_status()
            
            status_msg = (
                "🤖 AI AGENT STATUS\n"
                "=" * 30 + "\n\n"
                f"LLM: {self.settings.llm_host}:{self.settings.llm_port}\n"
                f"Notes folder: {self.settings.notes_input_dir}\n"
                f"Receipts folder: {self.settings.receipts_dir}\n"
                f"Output folder: {self.settings.notes_output_dir}\n\n"
                "AGENTS:\n"
                f"  • Gmail: {'✅ Active' if status['agents'].get('gmail') else '❌ Disabled'}\n"
                f"  • Notes: {'✅ Active' if status['agents'].get('notes') else '❌ Disabled'}\n"
                f"  • Expenses: {'✅ Active' if status['agents'].get('expenses') else '❌ Disabled'}\n\n"
                f"Commands processed: {status['history_count']}\n"
                f"Last command: {status.get('last_command', 'None')}\n"
                f"Last status: {status.get('last_status', 'None')}"
            )
            await update.message.reply_text(status_msg)
            
        except Exception as e:
            logger.error(f"Error showing status: {e}")
            await update.message.reply_text(f"❌ Error getting status: {str(e)}")
    
    def _format_response(self, result: dict, command: str) -> str:
        """Format the result dictionary into a readable message (plain text only)"""
        
        # Check if there was an error
        if not result.get('success'):
            error_msg = result.get('error', 'Unknown error')
            return f"❌ Command failed: {command}\n\nError: {error_msg}"
        
        # Get the actual result data
        data = result.get('result', {})
        
        # Format based on command type
        if 'notes' in command:
            if data.get('status') == 'success':
                response = (
                    f"✅ NOTES PROCESSING COMPLETE\n"
                    f"{'=' * 30}\n\n"
                    f"Notes processed: {data.get('notes_processed', 0)}\n"
                    f"Output file: {data.get('output_file', 'N/A')}\n\n"
                )
                if data.get('summary'):
                    summary = data.get('summary', 'No summary available')[:500]
                    response += f"Summary:\n{summary}"
                return response
            elif data.get('status') == 'no_notes':
                return "📝 No notes found in the notes_review folder.\n\nPlease add some .txt files to data/notes_review/"
            else:
                return f"❌ Notes processing failed: {data.get('message', 'Unknown error')}"
        
        elif 'receipt' in command:
            if data.get('status') == 'success':
                return (
                    f"✅ RECEIPTS PROCESSED\n"
                    f"{'=' * 30}\n\n"
                    f"Receipts processed: {data.get('processed_count', 0)}\n"
                    f"Total amount: ${data.get('total_amount', 0):.2f}\n\n"
                    f"{data.get('message', 'Processing complete.')}"
                )
            elif data.get('status') == 'no_receipts':
                return "🧾 No new receipts found in the receipts folder.\n\nPlease add receipts to data/receipts/"
            else:
                return f"❌ Receipt processing failed: {data.get('message', 'Unknown error')}"
        
        elif 'email' in command:
            if data.get('status') == 'success':
                return (
                    f"✅ EMAIL PROCESSING COMPLETE\n"
                    f"{'=' * 30}\n\n"
                    f"Emails processed: {data.get('processed', 0)}\n"
                    f"Marked as read: {data.get('marked_read', 0)}\n\n"
                    f"{data.get('message', 'Processing complete.')}"
                )
            else:
                return f"❌ Email processing failed: {data.get('message', 'Unknown error')}"
        
        elif 'expense_summary' in command or 'summary' in command:
            if data and 'total_expenses' in data:
                msg = f"📊 EXPENSE SUMMARY\n"
                msg += f"{'=' * 30}\n\n"
                msg += f"Total: ${data.get('total_expenses', 0):.2f}\n"
                msg += f"Average: ${data.get('average_expense', 0):.2f}\n"
                msg += f"Transactions: {data.get('transaction_count', 0)}\n\n"
                
                if data.get('by_category'):
                    msg += "BY CATEGORY:\n"
                    for category, amount in data.get('by_category', {}).items():
                        msg += f"  • {category}: ${amount:.2f}\n"
                return msg
            else:
                return "📊 No expense data available yet.\n\nProcess some receipts first with /process_receipts"
        
        else:
            # Generic response
            if data:
                return f"✅ Command executed: {command}\n\nResult: {data}"
            else:
                return f"✅ Command {command} executed successfully."
    
    def start(self):
        """Start the Telegram bot with optimized polling"""
        logger.info("Starting Telegram bot...")
        # Add poll_interval parameter to reduce API calls
        self.application.run_polling(
            allowed_updates=Update.ALL_TYPES,
            poll_interval=2.0,  # Check for updates every 2 seconds (default is ~0.5)
            timeout=10           # Long polling timeout
        )