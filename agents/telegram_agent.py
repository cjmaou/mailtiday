# ai_agent/agents/telegram_agent.py - Complete fixed version

import logging
from datetime import datetime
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
        # Core command handlers
        self.application.add_handler(CommandHandler("start", self.start_command))
        self.application.add_handler(CommandHandler("help", self.help_command))
        self.application.add_handler(CommandHandler("status", self.status_command))
        
        # Gmail unified agent
        self.application.add_handler(CommandHandler("gmail", self.gmail_command))
        
        # Expense command handlers
        self.application.add_handler(CommandHandler("process_notes", self.process_notes_command))
        self.application.add_handler(CommandHandler("process_receipts", self.process_receipts_command))
        self.application.add_handler(CommandHandler("expense_summary", self.expense_summary_command))
        
        # Credit card command handlers
        self.application.add_handler(CommandHandler("process_credit_cards", self.process_credit_cards_command))
        self.application.add_handler(CommandHandler("credit_summary", self.credit_summary_command))
        self.application.add_handler(CommandHandler("credit_categories", self.credit_categories_command))
        
        # Scheduler command handlers
        self.application.add_handler(CommandHandler("scheduler_status", self.scheduler_status_command))
        self.application.add_handler(CommandHandler("scheduler_enable", self.scheduler_enable_command))
        self.application.add_handler(CommandHandler("scheduler_disable", self.scheduler_disable_command))
        
        # Callback handler for button clicks
        self.application.add_handler(CallbackQueryHandler(self.button_callback))
        
        # Handle unknown commands
        self.application.add_handler(MessageHandler(filters.COMMAND, self.unknown_command))
        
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
                InlineKeyboardButton("📧 Gmail", callback_data="cmd_gmail"),
                InlineKeyboardButton("📝 Process Notes", callback_data="cmd_process_notes"),
            ],
            [
                InlineKeyboardButton("🧾 Process Receipts", callback_data="cmd_process_receipts"),
                InlineKeyboardButton("💰 Expense Summary", callback_data="cmd_expense_summary"),
            ],
            [
                InlineKeyboardButton("💳 Credit Cards", callback_data="cmd_process_credit_cards"),
                InlineKeyboardButton("📊 Credit Summary", callback_data="cmd_credit_summary"),
            ],
            [
                InlineKeyboardButton("🏷️ Credit Categories", callback_data="cmd_credit_categories"),
                InlineKeyboardButton("📊 Status", callback_data="cmd_status"),
            ],
            [
                InlineKeyboardButton("⏰ Scheduler", callback_data="cmd_scheduler_status"),
                InlineKeyboardButton("❓ Help", callback_data="cmd_help"),
            ]
        ]
        
        reply_markup = InlineKeyboardMarkup(keyboard)
        
        help_text = (
            "🤖 *AI Agent Commands*\n\n"
            "*Click any button below:*\n\n"
            "📧 `/gmail` - Process Gmail (download receipts, bank transactions)\n"
            "📝 `/process_notes` - Process notes folder\n"
            "🧾 `/process_receipts` - Process receipts\n"
            "💰 `/expense_summary` - Expense summary\n"
            "💳 `/process_credit_cards` - Process credit card statements\n"
            "📊 `/credit_summary` - Credit card summary\n"
            "🏷️ `/credit_categories` - Spending by category\n"
            "📊 `/status` - Agent status\n"
            "⏰ `/scheduler_status` - Scheduler status\n"
            "❓ `/help` - This help"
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
        elif command == "gmail":
            await self.gmail_callback(query)
        elif command == "process_notes":
            await self.process_notes_callback(query)
        elif command == "process_receipts":
            await self.process_receipts_callback(query)
        elif command == "expense_summary":
            await self.expense_summary_callback(query)
        elif command == "process_credit_cards":
            await self.process_credit_cards_callback(query)
        elif command == "credit_summary":
            await self.credit_summary_callback(query)
        elif command == "credit_categories":
            await self.credit_categories_callback(query)
        elif command == "scheduler_status":
            await self.scheduler_status_callback(query)
        else:
            await query.edit_message_text(f"❌ Unknown command: {command}")
    
    async def show_help_callback(self, query):
        """Show help in callback"""
        keyboard = [
            [
                InlineKeyboardButton("📧 Gmail", callback_data="cmd_gmail"),
                InlineKeyboardButton("📝 Process Notes", callback_data="cmd_process_notes"),
            ],
            [
                InlineKeyboardButton("🧾 Process Receipts", callback_data="cmd_process_receipts"),
                InlineKeyboardButton("💰 Expense Summary", callback_data="cmd_expense_summary"),
            ],
            [
                InlineKeyboardButton("💳 Credit Cards", callback_data="cmd_process_credit_cards"),
                InlineKeyboardButton("📊 Credit Summary", callback_data="cmd_credit_summary"),
            ],
            [
                InlineKeyboardButton("🏷️ Credit Categories", callback_data="cmd_credit_categories"),
                InlineKeyboardButton("📊 Status", callback_data="cmd_status"),
            ],
            [
                InlineKeyboardButton("⏰ Scheduler", callback_data="cmd_scheduler_status"),
                InlineKeyboardButton("❓ Help", callback_data="cmd_help"),
            ]
        ]
        
        reply_markup = InlineKeyboardMarkup(keyboard)
        help_text = "🤖 *AI Agent Commands*\n\nClick a button to execute:"
        
        await query.edit_message_text(help_text, parse_mode='Markdown', reply_markup=reply_markup)
    
    # ========== STATUS CALLBACK ==========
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
                f"  • Expenses: {'✅' if status['agents'].get('expenses') else '❌'}\n"
                f"  • Credit Cards: {'✅' if status['agents'].get('credit_cards') else '❌'}\n\n"
                f"*Commands processed:* {status['history_count']}"
            )
            await query.edit_message_text(status_msg, parse_mode='Markdown')
            
        except Exception as e:
            logger.error(f"Status callback error: {e}")
            await query.edit_message_text(f"❌ Error: {str(e)}")
    
    # ========== GMAIL CALLBACK ==========
    async def gmail_callback(self, query):
        """Handle Gmail button click"""
        await query.edit_message_text("📧 Processing Gmail... Please wait.")
        
        try:
            if not self.master_agent.gmail_unified:
                await query.edit_message_text("❌ Gmail agent not available")
                return
            
            result = self.master_agent.gmail_unified.run()
            
            msg = f"✅ *Gmail Complete*\n\n"
            msg += f"📧 Scanned: {result.get('scanned', 0)}\n"
            msg += f"💰 Total: ${result.get('expenses_total', 0):.2f}"
            await query.edit_message_text(msg, parse_mode='Markdown')
            
        except Exception as e:
            logger.error(f"Gmail callback error: {e}")
            await query.edit_message_text(f"❌ Error: {str(e)}")
    
    # ========== EXPENSE CALLBACKS ==========
    async def process_notes_callback(self, query):
        """Handle process notes button click"""
        await query.edit_message_text("📝 Processing notes...")
        
        try:
            result = self.master_agent.execute("process_notes")
            
            if result.get('success'):
                data = result.get('result', {})
                msg = f"✅ *Notes Complete*\n📄 Processed: {data.get('notes_processed', 0)}"
                await query.edit_message_text(msg, parse_mode='Markdown')
            else:
                await query.edit_message_text(f"❌ Error: {result.get('error', 'Unknown')}")
            
        except Exception as e:
            await query.edit_message_text(f"❌ Error: {str(e)}")
    
    async def process_receipts_callback(self, query):
        """Handle process receipts button click"""
        await query.edit_message_text("🧾 Processing receipts...")
        
        try:
            result = self.master_agent.execute("process_receipts")
            
            if result.get('success'):
                data = result.get('result', {})
                msg = f"✅ *Receipts*\n✅ Success: {data.get('successful', 0)}\n💰 Total: ${data.get('total_amount', 0):.2f}"
                await query.edit_message_text(msg, parse_mode='Markdown')
            else:
                await query.edit_message_text(f"❌ Error: {result.get('error', 'Unknown')}")
            
        except Exception as e:
            await query.edit_message_text(f"❌ Error: {str(e)}")
    
    async def expense_summary_callback(self, query):
        """Handle expense summary button click"""
        await query.edit_message_text("📊 Getting expense summary...")
        
        try:
            if not self.master_agent.expenses_agent:
                await query.edit_message_text("❌ Expenses agent not available")
                return
            
            summary = self.master_agent.expenses_agent.get_expense_summary()
            
            if summary.get('status') == 'success':
                msg = f"📊 *Expenses*\n💰 Total: ${summary.get('total_expenses', 0):.2f}\n📝 Count: {summary.get('transaction_count', 0)}"
                await query.edit_message_text(msg, parse_mode='Markdown')
            else:
                await query.edit_message_text(f"📊 {summary.get('message', 'No data')}")
                
        except Exception as e:
            await query.edit_message_text(f"❌ Error: {str(e)}")
    
    # ========== CREDIT CARD CALLBACKS ==========
    async def process_credit_cards_callback(self, query):
        """Handle process credit cards button click"""
        await query.edit_message_text("💳 Processing credit cards...")
        
        try:
            if not self.master_agent.credit_card_agent:
                await query.edit_message_text("❌ Credit card agent not available")
                return
            
            result = self.master_agent.credit_card_agent.process_statements()
            
            if result.get('status') == 'success':
                msg = f"✅ *Credit Cards*\n💳 Transactions: {result.get('new_transactions', 0)}\n💰 Total: ${result.get('total_spent_cad', 0):.2f}"
                await query.edit_message_text(msg, parse_mode='Markdown')
            else:
                await query.edit_message_text(f"❌ {result.get('message', 'Unknown error')}")
                
        except Exception as e:
            await query.edit_message_text(f"❌ Error: {str(e)}")
    
    async def credit_summary_callback(self, query):
        """Handle credit summary button click"""
        await query.edit_message_text("📊 Getting credit summary...")
        
        try:
            if not self.master_agent.credit_card_agent:
                await query.edit_message_text("❌ Credit card agent not available")
                return
            
            now = datetime.now()
            summary = self.master_agent.credit_card_agent.get_summary_up_to_date(now.year, now.month)
            
            if summary.get('status') == 'success' and summary.get('data'):
                msg = "💳 *Credit Summary*\n"
                for row in summary['data']:
                    msg += f"\n*{row['bank']}*: ${row['net_spent']:.2f} ({row['transaction_count']} txns)"
                await query.edit_message_text(msg, parse_mode='Markdown')
            else:
                await query.edit_message_text(f"📊 {summary.get('message', 'No data')}")
                
        except Exception as e:
            logger.error(f"Credit summary callback error: {e}")
            await query.edit_message_text(f"❌ Error: {str(e)}")
    
    async def credit_categories_callback(self, query):
        """Handle credit categories button click"""
        await query.edit_message_text("🏷️ Getting category breakdown...")
        
        try:
            if not self.master_agent.credit_card_agent:
                await query.edit_message_text("❌ Credit card agent not available")
                return
            
            now = datetime.now()
            details_file = self.master_agent.credit_card_agent.output_dir / f"credit_details_{now.year}_{now.month:02d}.csv"
            
            if details_file.exists():
                import csv
                categories = {}
                with open(details_file, 'r') as f:
                    reader = csv.DictReader(f)
                    for row in reader:
                        cat = row['category']
                        categories[cat] = categories.get(cat, 0) + float(row['amount'])
                
                if categories:
                    msg = "🏷️ *Top Categories*\n"
                    for cat, amt in sorted(categories.items(), key=lambda x: x[1], reverse=True)[:5]:
                        msg += f"\n  • {cat}: ${amt:.2f}"
                    await query.edit_message_text(msg, parse_mode='Markdown')
                else:
                    await query.edit_message_text("🏷️ No category data")
            else:
                await query.edit_message_text("🏷️ Run /process_credit_cards first")
                
        except Exception as e:
            await query.edit_message_text(f"❌ Error: {str(e)}")
    
    # ========== SCHEDULER CALLBACK ==========
    async def scheduler_status_callback(self, query):
        """Handle scheduler status button click"""
        status = self.master_agent.get_scheduler_status()
        
        msg = f"⏰ *Scheduler*\nRunning: {'✅' if status['running'] else '❌'}\n\n"
        for task in status['tasks']:
            msg += f"• {task['name']}: {task['interval_minutes']}min {'✅' if task['enabled'] else '❌'}\n"
        
        await query.edit_message_text(msg, parse_mode='Markdown')
    
    # ========== REGULAR COMMAND HANDLERS ==========
    async def status_command(self, update: Update, context: ContextTypes.DEFAULT_TYPE):
        """Handle /status command"""
        try:
            status = self.master_agent.get_status()
            
            status_msg = (
                "🤖 *AI Agent Status*\n\n"
                f"*LLM:* {self.settings.llm_host}:{self.settings.llm_port}\n"
                f"*Agents:*\n"
                f"  • Gmail: {'✅' if status['agents'].get('gmail') else '❌'}\n"
                f"  • Notes: {'✅' if status['agents'].get('notes') else '❌'}\n"
                f"  • Expenses: {'✅' if status['agents'].get('expenses') else '❌'}\n"
                f"  • Credit Cards: {'✅' if status['agents'].get('credit_cards') else '❌'}\n"
            )
            await update.message.reply_text(status_msg, parse_mode='Markdown')
            
        except Exception as e:
            await update.message.reply_text(f"❌ Error: {str(e)}")
    
    async def gmail_command(self, update: Update, context: ContextTypes.DEFAULT_TYPE):
        """Handle /gmail command"""
        await update.message.reply_text("📧 Processing Gmail...")
        
        try:
            if not self.master_agent.gmail_unified:
                await update.message.reply_text("❌ Gmail agent not available")
                return
            
            result = self.master_agent.gmail_unified.run()
            await update.message.reply_text(f"✅ Complete: ${result.get('expenses_total', 0):.2f}")
            
        except Exception as e:
            await update.message.reply_text(f"❌ Error: {str(e)}")
    
    async def process_notes_command(self, update: Update, context: ContextTypes.DEFAULT_TYPE):
        """Handle /process_notes command"""
        await update.message.reply_text("📝 Processing notes...")
        
        try:
            result = self.master_agent.execute("process_notes")
            msg = "✅ Notes complete" if result.get('success') else f"❌ {result.get('error')}"
            await update.message.reply_text(msg)
            
        except Exception as e:
            await update.message.reply_text(f"❌ Error: {str(e)}")
    
    async def process_receipts_command(self, update: Update, context: ContextTypes.DEFAULT_TYPE):
        """Handle /process_receipts command"""
        await update.message.reply_text("🧾 Processing receipts...")
        
        try:
            result = self.master_agent.execute("process_receipts")
            data = result.get('result', {})
            if result.get('success'):
                await update.message.reply_text(f"✅ {data.get('successful', 0)} added, {data.get('failed', 0)} failed")
            else:
                await update.message.reply_text(f"❌ {result.get('error')}")
            
        except Exception as e:
            await update.message.reply_text(f"❌ Error: {str(e)}")
    
    async def expense_summary_command(self, update: Update, context: ContextTypes.DEFAULT_TYPE):
        """Handle /expense_summary command"""
        await update.message.reply_text("📊 Getting expense summary...")
        
        try:
            if not self.master_agent.expenses_agent:
                await update.message.reply_text("❌ Expenses agent not available")
                return
            
            summary = self.master_agent.expenses_agent.get_expense_summary()
            
            if summary.get('status') == 'success':
                await update.message.reply_text(f"📊 Total: ${summary.get('total_expenses', 0):.2f}")
            else:
                await update.message.reply_text(f"📊 {summary.get('message', 'No data')}")
                
        except Exception as e:
            await update.message.reply_text(f"❌ Error: {str(e)}")
    
    async def process_credit_cards_command(self, update: Update, context: ContextTypes.DEFAULT_TYPE):
        """Handle /process_credit_cards command"""
        await update.message.reply_text("💳 Processing credit cards...")
        
        try:
            if not self.master_agent.credit_card_agent:
                await update.message.reply_text("❌ Credit card agent not available")
                return
            
            result = self.master_agent.credit_card_agent.process_statements()
            
            if result.get('status') == 'success':
                await update.message.reply_text(f"✅ ${result.get('total_spent_cad', 0):.2f}")
            else:
                await update.message.reply_text(f"❌ {result.get('message')}")
                
        except Exception as e:
            await update.message.reply_text(f"❌ Error: {str(e)}")
    
    async def credit_summary_command(self, update: Update, context: ContextTypes.DEFAULT_TYPE):
        """Handle /credit_summary command"""
        await update.message.reply_text("📊 Getting credit summary...")
        
        try:
            if not self.master_agent.credit_card_agent:
                await update.message.reply_text("❌ Credit card agent not available")
                return
            
            now = datetime.now()
            summary = self.master_agent.credit_card_agent.get_summary_up_to_date(now.year, now.month)
            
            if summary.get('status') == 'success' and summary.get('data'):
                msg = "💳 Credit Summary\n"
                for row in summary['data']:
                    msg += f"\n{row['bank']}: ${row['net_spent']:.2f}"
                await update.message.reply_text(msg)
            else:
                await update.message.reply_text(f"📊 {summary.get('message', 'No data')}")
                
        except Exception as e:
            await update.message.reply_text(f"❌ Error: {str(e)}")
    
    async def credit_categories_command(self, update: Update, context: ContextTypes.DEFAULT_TYPE):
        """Handle /credit_categories command"""
        await update.message.reply_text("🏷️ Getting category breakdown...")
        
        try:
            if not self.master_agent.credit_card_agent:
                await update.message.reply_text("❌ Credit card agent not available")
                return
            
            now = datetime.now()
            details_file = self.master_agent.credit_card_agent.output_dir / f"credit_details_{now.year}_{now.month:02d}.csv"
            
            if details_file.exists():
                import csv
                categories = {}
                with open(details_file, 'r') as f:
                    reader = csv.DictReader(f)
                    for row in reader:
                        cat = row['category']
                        categories[cat] = categories.get(cat, 0) + float(row['amount'])
                
                if categories:
                    msg = "🏷️ Top Categories\n"
                    for cat, amt in sorted(categories.items(), key=lambda x: x[1], reverse=True)[:5]:
                        msg += f"\n• {cat}: ${amt:.2f}"
                    await update.message.reply_text(msg)
                else:
                    await update.message.reply_text("🏷️ No category data")
            else:
                await update.message.reply_text("🏷️ Run /process_credit_cards first")
                
        except Exception as e:
            await update.message.reply_text(f"❌ Error: {str(e)}")
    
    async def scheduler_status_command(self, update: Update, context: ContextTypes.DEFAULT_TYPE):
        """Handle /scheduler_status command"""
        status = self.master_agent.get_scheduler_status()
        
        msg = f"⏰ Scheduler\nRunning: {'Yes' if status['running'] else 'No'}\n\n"
        for task in status['tasks']:
            msg += f"• {task['name']}: {task['interval_minutes']}min ({'ON' if task['enabled'] else 'OFF'})\n"
        
        await update.message.reply_text(msg)
    
    async def scheduler_enable_command(self, update: Update, context: ContextTypes.DEFAULT_TYPE):
        """Handle /scheduler_enable command"""
        if not context.args:
            await update.message.reply_text("Usage: /scheduler_enable <task_name>\nTasks: process_notes, process_receipts, process_emails")
            return
        
        task_name = context.args[0]
        for task in self.master_agent.scheduler.tasks:
            if task['name'] == task_name:
                task['enabled'] = True
                await update.message.reply_text(f"✅ Enabled: {task_name}")
                return
        
        await update.message.reply_text(f"❌ Task '{task_name}' not found. Available: process_notes, process_receipts, process_emails")
    
    async def scheduler_disable_command(self, update: Update, context: ContextTypes.DEFAULT_TYPE):
        """Handle /scheduler_disable command"""
        if not context.args:
            await update.message.reply_text("Usage: /scheduler_disable <task_name>\nTasks: process_notes, process_receipts, process_emails")
            return
        
        task_name = context.args[0]
        for task in self.master_agent.scheduler.tasks:
            if task['name'] == task_name:
                task['enabled'] = False
                await update.message.reply_text(f"✅ Disabled: {task_name}")
                return
        
        await update.message.reply_text(f"❌ Task '{task_name}' not found. Available: process_notes, process_receipts, process_emails")
    
    async def unknown_command(self, update: Update, context: ContextTypes.DEFAULT_TYPE):
        """Handle unknown commands"""
        await update.message.reply_text(
            "❓ Unknown command.\n\nType /help to see available commands."
        )
    
    def start(self):
        """Start the Telegram bot with reduced polling frequency"""
        logger.info("Starting Telegram bot...")
        self.application.run_polling(
            allowed_updates=Update.ALL_TYPES,
            poll_interval=2.0,
            timeout=10
        )


__all__ = ['TelegramAgent']