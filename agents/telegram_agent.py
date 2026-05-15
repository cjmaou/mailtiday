# ai_agent/agents/telegram_agent.py - Add __all__ at the end

import logging
from telegram import Update, InlineKeyboardButton, InlineKeyboardMarkup
from telegram.ext import Application, CommandHandler, MessageHandler, filters, ContextTypes, CallbackQueryHandler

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
        
        logger.info("TelegramAgent initialized successfully")
    
    def setup_handlers(self):
        """Register all command handlers"""
        # Command handlers
        self.application.add_handler(CommandHandler("start", self.start_command))
        self.application.add_handler(CommandHandler("help", self.help_command))
        self.application.add_handler(CommandHandler("status", self.status_command))
        self.application.add_handler(CommandHandler("process_notes", self.process_notes_command))
        self.application.add_handler(CommandHandler("process_receipts", self.process_receipts_command))
        self.application.add_handler(CommandHandler("process_emails", self.process_emails_command))
        self.application.add_handler(CommandHandler("expense_summary", self.expense_summary_command))
        
        # Callback handler for button clicks
        self.application.add_handler(CallbackQueryHandler(self.button_callback))
        
        # Handle unknown commands
        self.application.add_handler(MessageHandler(filters.COMMAND, self.unknown_command))

        # scheduler status command
        # Add scheduler command handlers
        self.application.add_handler(CommandHandler("scheduler_status", self.scheduler_status_command))
        self.application.add_handler(CommandHandler("scheduler_enable", self.scheduler_enable_command))
        self.application.add_handler(CommandHandler("scheduler_disable", self.scheduler_disable_command))
        
        logger.info("Handlers registered with button support")
    
    async def start_command(self, update: Update, context: ContextTypes.DEFAULT_TYPE):
        """Handle /start command"""
        await self.show_help_with_buttons(update)
    
    async def help_command(self, update: Update, context: ContextTypes.DEFAULT_TYPE):
        """Handle /help command"""
        await self.show_help_with_buttons(update)
    
    async def show_help_with_buttons(self, update: Update):
        """Show help message with clickable buttons"""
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
                InlineKeyboardButton("❓ Help", callback_data="cmd_help"),
            ]
        ]
        
        reply_markup = InlineKeyboardMarkup(keyboard)
        
        help_text = (
            "🤖 *AI Agent Commands*\n\n"
            "Click any button below to execute a command:\n\n"
            "Or type commands manually:\n"
            "• `/process_emails` - Check Gmail\n"
            "• `/process_notes` - Process notes folder\n"
            "• `/process_receipts` - Process receipts\n"
            "• `/expense_summary` - Get expense summary\n"
            "• `/status` - Check agent status\n"
            "• `/help` - Show this help"
        )
        
        await update.message.reply_text(help_text, parse_mode='Markdown', reply_markup=reply_markup)
    
    async def button_callback(self, update: Update, context: ContextTypes.DEFAULT_TYPE):
        """Handle button clicks"""
        query = update.callback_query
        await query.answer()
        
        command = query.data.replace("cmd_", "")
        
        if command == "help":
            await self.show_help_callback(query)
        elif command == "status":
            await self.status_callback(query)
        elif command == "process_notes":
            await self.process_notes_callback(query)
        elif command == "process_receipts":
            await self.process_receipts_callback(query)
        elif command == "process_emails":
            await self.process_emails_callback(query)
        elif command == "expense_summary":
            await self.expense_summary_callback(query)
    
    ###
    async def show_help_callback(self, query):
        """Show help in callback with scheduler buttons"""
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
                InlineKeyboardButton("⏰ Scheduler Status", callback_data="cmd_scheduler_status"),
            ],
            [
                InlineKeyboardButton("❓ Help", callback_data="cmd_help"),
            ]
        ]
        
        reply_markup = InlineKeyboardMarkup(keyboard)
        help_text = "🤖 *AI Agent Commands*\n\nClick a button to execute:"
        
        await query.edit_message_text(help_text, parse_mode='Markdown', reply_markup=reply_markup)
    ###
    
    async def status_callback(self, query):
        """Handle status button click"""
        await query.edit_message_text("📊 Checking status...")
        
        try:
            status = self.master_agent.get_status()
            
            status_msg = (
                "🤖 *AI Agent Status*\n\n"
                f"*LLM:* {self.settings.llm_host}:{self.settings.llm_port}\n"
                f"*Model:* {self.settings.llm_model}\n\n"
                f"*Agents:*\n"
                f"  • Gmail: {'✅' if status['agents'].get('gmail') else '❌'}\n"
                f"  • Notes: {'✅' if status['agents'].get('notes') else '❌'}\n"
                f"  • Expenses: {'✅' if status['agents'].get('expenses') else '❌'}\n\n"
                f"*Commands processed:* {status['history_count']}"
            )
            await query.edit_message_text(status_msg, parse_mode='Markdown')
            
        except Exception as e:
            logger.error(f"Status callback error: {e}")
            await query.edit_message_text(f"❌ Error: {str(e)}")
    
    async def process_notes_callback(self, query):
        """Handle process notes button click"""
        await query.edit_message_text("📝 Processing notes... Please wait.")
        
        try:
            result = self.master_agent.execute("process_notes")
            
            if result.get('success'):
                data = result.get('result', {})
                msg = f"✅ *Notes Processing Complete*\n\n"
                msg += f"📄 Notes processed: {data.get('notes_processed', 0)}\n"
                if data.get('output_file'):
                    msg += f"📁 Output: {data.get('output_file')}"
            else:
                msg = f"❌ *Error*\n{result.get('error', 'Unknown error')}"
            
            await query.edit_message_text(msg, parse_mode='Markdown')
            
        except Exception as e:
            logger.error(f"Process notes callback error: {e}")
            await query.edit_message_text(f"❌ Error: {str(e)}")
    
    async def process_receipts_callback(self, query):
        """Handle process receipts button click"""
        await query.edit_message_text("🧾 Processing receipts... Please wait.")
        
        try:
            result = self.master_agent.execute("process_receipts")
            
            if result.get('success'):
                data = result.get('result', {})
                msg = f"✅ *Receipts Processed*\n\n"
                msg += f"✅ Successful: {data.get('successful', 0)}\n"
                msg += f"❌ Failed: {data.get('failed', 0)}\n"
                msg += f"💰 Total: ${data.get('total_amount', 0):.2f}"
            else:
                msg = f"❌ *Error*\n{result.get('error', 'Unknown error')}"
            
            await query.edit_message_text(msg, parse_mode='Markdown')
            
        except Exception as e:
            logger.error(f"Process receipts callback error: {e}")
            await query.edit_message_text(f"❌ Error: {str(e)}")
    
    async def process_emails_callback(self, query):
        """Handle process emails button click"""
        await query.edit_message_text("📧 Processing emails... Please wait.")
        
        try:
            result = self.master_agent.execute("process_emails")
            
            if result.get('success'):
                data = result.get('result', {})
                msg = f"✅ *Email Processing Complete*\n\n"
                msg += f"📧 Processed: {data.get('processed', 0)}\n"
                msg += f"✓ Marked as read: {data.get('marked_read', 0)}"
            else:
                msg = f"❌ *Error*\n{result.get('error', 'Unknown error')}"
            
            await query.edit_message_text(msg, parse_mode='Markdown')
            
        except Exception as e:
            logger.error(f"Process emails callback error: {e}")
            await query.edit_message_text(f"❌ Error: {str(e)}")
    
    async def expense_summary_callback(self, query):
        """Handle expense summary button click"""
        await query.edit_message_text("📊 Generating expense summary...")
        
        try:
            if not hasattr(self.master_agent, 'expenses_agent') or not self.master_agent.expenses_agent:
                await query.edit_message_text("❌ Expenses agent not available")
                return
            
            summary = self.master_agent.expenses_agent.get_expense_summary()
            
            if summary.get('status') == 'success':
                msg = f"📊 *Expense Summary*\n\n"
                msg += f"💰 Total: ${summary.get('total_expenses', 0):.2f}\n"
                msg += f"📊 Average: ${summary.get('average_expense', 0):.2f}\n"
                msg += f"📝 Transactions: {summary.get('transaction_count', 0)}\n\n"
                
                if summary.get('by_category'):
                    msg += "*By Category:*\n"
                    for cat, amt in summary.get('by_category', {}).items():
                        msg += f"  • {cat}: ${amt:.2f}\n"
                
                await query.edit_message_text(msg, parse_mode='Markdown')
            else:
                msg = summary.get('message', 'No expense data available')
                await query.edit_message_text(f"📊 {msg}")
                
        except Exception as e:
            logger.error(f"Expense summary callback error: {e}")
            await query.edit_message_text(f"❌ Error: {str(e)}")
    
    # Regular command handlers
    async def status_command(self, update: Update, context: ContextTypes.DEFAULT_TYPE):
        """Handle /status command"""
        try:
            status = self.master_agent.get_status()
            
            status_msg = (
                "🤖 *AI Agent Status*\n\n"
                f"*LLM:* {self.settings.llm_host}:{self.settings.llm_port}\n"
                f"*Model:* {self.settings.llm_model}\n\n"
                f"*Agents:*\n"
                f"  • Gmail: {'✅' if status['agents'].get('gmail') else '❌'}\n"
                f"  • Notes: {'✅' if status['agents'].get('notes') else '❌'}\n"
                f"  • Expenses: {'✅' if status['agents'].get('expenses') else '❌'}\n\n"
                f"*Commands processed:* {status['history_count']}"
            )
            await update.message.reply_text(status_msg, parse_mode='Markdown')
            
        except Exception as e:
            logger.error(f"Status command error: {e}")
            await update.message.reply_text(f"❌ Error: {str(e)}")
    
    async def process_notes_command(self, update: Update, context: ContextTypes.DEFAULT_TYPE):
        """Handle /process_notes command"""
        await update.message.reply_text("📝 Processing notes... Please wait.")
        
        try:
            result = self.master_agent.execute("process_notes")
            
            if result.get('success'):
                data = result.get('result', {})
                msg = f"✅ *Notes Processing Complete*\n\n"
                msg += f"📄 Notes processed: {data.get('notes_processed', 0)}\n"
                if data.get('output_file'):
                    msg += f"📁 Output: {data.get('output_file')}"
            else:
                msg = f"❌ *Error*\n{result.get('error', 'Unknown error')}"
            
            await update.message.reply_text(msg, parse_mode='Markdown')
            
        except Exception as e:
            logger.error(f"Process notes error: {e}")
            await update.message.reply_text(f"❌ Error: {str(e)}")
    
    async def process_receipts_command(self, update: Update, context: ContextTypes.DEFAULT_TYPE):
        """Handle /process_receipts command"""
        await update.message.reply_text("🧾 Processing receipts... Please wait.")
        
        try:
            result = self.master_agent.execute("process_receipts")
            
            if result.get('success'):
                data = result.get('result', {})
                msg = f"✅ *Receipts Processed*\n\n"
                msg += f"✅ Successful: {data.get('successful', 0)}\n"
                msg += f"❌ Failed: {data.get('failed', 0)}\n"
                msg += f"💰 Total: ${data.get('total_amount', 0):.2f}"
            else:
                msg = f"❌ *Error*\n{result.get('error', 'Unknown error')}"
            
            await update.message.reply_text(msg, parse_mode='Markdown')
            
        except Exception as e:
            logger.error(f"Process receipts error: {e}")
            await update.message.reply_text(f"❌ Error: {str(e)}")
    
    async def process_emails_command(self, update: Update, context: ContextTypes.DEFAULT_TYPE):
        """Handle /process_emails command"""
        await update.message.reply_text("📧 Processing emails... Please wait.")
        
        try:
            result = self.master_agent.execute("process_emails")
            
            if result.get('success'):
                data = result.get('result', {})
                msg = f"✅ *Email Processing Complete*\n\n"
                msg += f"📧 Processed: {data.get('processed', 0)}\n"
                msg += f"✓ Marked as read: {data.get('marked_read', 0)}"
            else:
                msg = f"❌ *Error*\n{result.get('error', 'Unknown error')}"
            
            await update.message.reply_text(msg, parse_mode='Markdown')
            
        except Exception as e:
            logger.error(f"Process emails error: {e}")
            await update.message.reply_text(f"❌ Error: {str(e)}")
    
    async def expense_summary_command(self, update: Update, context: ContextTypes.DEFAULT_TYPE):
        """Handle /expense_summary command"""
        await update.message.reply_text("📊 Generating expense summary...")
        
        try:
            if not hasattr(self.master_agent, 'expenses_agent') or not self.master_agent.expenses_agent:
                await update.message.reply_text("❌ Expenses agent not available")
                return
            
            summary = self.master_agent.expenses_agent.get_expense_summary()
            
            if summary.get('status') == 'success':
                msg = f"📊 *Expense Summary*\n\n"
                msg += f"💰 Total: ${summary.get('total_expenses', 0):.2f}\n"
                msg += f"📊 Average: ${summary.get('average_expense', 0):.2f}\n"
                msg += f"📝 Transactions: {summary.get('transaction_count', 0)}\n\n"
                
                if summary.get('by_category'):
                    msg += "*By Category:*\n"
                    for cat, amt in summary.get('by_category', {}).items():
                        msg += f"  • {cat}: ${amt:.2f}\n"
                
                await update.message.reply_text(msg, parse_mode='Markdown')
            else:
                msg = summary.get('message', 'No expense data available')
                await update.message.reply_text(f"📊 {msg}")
                
        except Exception as e:
            logger.error(f"Expense summary error: {e}")
            await update.message.reply_text(f"❌ Error: {str(e)}")
    
    async def unknown_command(self, update: Update, context: ContextTypes.DEFAULT_TYPE):
        """Handle unknown commands"""
        await update.message.reply_text(
            "❓ Unknown command.\n\n"
            "Type /help to see available commands with clickable buttons."
        )
    
    def start(self):
        """Start the Telegram bot with reduced polling frequency"""
        logger.info("Starting Telegram bot with button support...")
        self.application.run_polling(
            allowed_updates=Update.ALL_TYPES,
            poll_interval=2.0,
            timeout=10
        )

    async def scheduler_status_command(self, update: Update, context: ContextTypes.DEFAULT_TYPE):
        """Handle /scheduler_status command"""
        status = self.master_agent.get_scheduler_status()
        
        msg = "⏰ *Scheduler Status*\n\n"
        msg += f"Running: {'✅' if status['running'] else '❌'}\n\n"
        msg += "*Tasks:*\n"
        
        for task in status['tasks']:
            msg += f"\n• *{task['name']}*\n"
            msg += f"  Interval: {task['interval_minutes']} minutes\n"
            msg += f"  Enabled: {'✅' if task['enabled'] else '❌'}\n"
            if task['last_run']:
                msg += f"  Last run: {task['last_run'][:19]}\n"
            if task['next_run']:
                msg += f"  Next run: {task['next_run'][:19]}\n"
        
        await update.message.reply_text(msg, parse_mode='Markdown')

    # Add to TelegramAgent class in telegram_agent.py
    async def scheduler_enable_command(self, update: Update, context: ContextTypes.DEFAULT_TYPE):
        """Handle /scheduler_enable command"""
        try:
            if not context.args:
                await update.message.reply_text(
                    "❌ Please specify a task name.\n\n"
                    "Available tasks: process_notes, process_receipts, process_emails\n\n"
                    "Example: /scheduler_enable process_receipts"
                )
                return
            
            task_name = context.args[0]
            
            # Find and enable task
            tasks = self.master_agent.scheduler.tasks
            for task in tasks:
                if task['name'] == task_name:
                    task['enabled'] = True
                    await update.message.reply_text(f"✅ Enabled scheduled task: {task_name}")
                    return
            
            await update.message.reply_text(f"❌ Task '{task_name}' not found. Available: process_notes, process_receipts, process_emails")
            
        except Exception as e:
            logger.error(f"Scheduler enable error: {e}")
            await update.message.reply_text(f"❌ Error: {str(e)}")

    async def scheduler_disable_command(self, update: Update, context: ContextTypes.DEFAULT_TYPE):
        """Handle /scheduler_disable command"""
        try:
            if not context.args:
                await update.message.reply_text(
                    "❌ Please specify a task name.\n\n"
                    "Available tasks: process_notes, process_receipts, process_emails\n\n"
                    "Example: /scheduler_disable process_notes"
                )
                return
            
            task_name = context.args[0]
            
            # Find and disable task
            tasks = self.master_agent.scheduler.tasks
            for task in tasks:
                if task['name'] == task_name:
                    task['enabled'] = False
                    await update.message.reply_text(f"✅ Disabled scheduled task: {task_name}")
                    return
            
            await update.message.reply_text(f"❌ Task '{task_name}' not found. Available: process_notes, process_receipts, process_emails")
            
        except Exception as e:
            logger.error(f"Scheduler disable error: {e}")
            await update.message.reply_text(f"❌ Error: {str(e)}")



# IMPORTANT: Add this at the end of the file to export the class
__all__ = ['TelegramAgent']