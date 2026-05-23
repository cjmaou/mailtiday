# ai_agent/agents/telegram_agent.py - Complete fixed version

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
        # Core command handlers
        self.application.add_handler(CommandHandler("start", self.start_command))
        self.application.add_handler(CommandHandler("help", self.help_command))
        self.application.add_handler(CommandHandler("status", self.status_command))
        
        # Expense command handlers
        self.application.add_handler(CommandHandler("process_notes", self.process_notes_command))
        self.application.add_handler(CommandHandler("process_receipts", self.process_receipts_command))
        self.application.add_handler(CommandHandler("process_emails", self.process_emails_command))
        self.application.add_handler(CommandHandler("expense_summary", self.expense_summary_command))
        
        # Credit card command handlers
        self.application.add_handler(CommandHandler("process_credit_cards", self.process_credit_cards_command))
        self.application.add_handler(CommandHandler("credit_summary", self.credit_summary_command))
        self.application.add_handler(CommandHandler("credit_details", self.credit_details_command))
        self.application.add_handler(CommandHandler("credit_categories", self.credit_categories_command))

        
        # Scheduler command handlers
        self.application.add_handler(CommandHandler("scheduler_status", self.scheduler_status_command))
        self.application.add_handler(CommandHandler("scheduler_enable", self.scheduler_enable_command))
        self.application.add_handler(CommandHandler("scheduler_disable", self.scheduler_disable_command))
        
        # Triage handler
        self.application.add_handler(CommandHandler("triage", self.triage_command))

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
                InlineKeyboardButton("📧 Process Emails", callback_data="cmd_process_emails"),
                InlineKeyboardButton("📝 Process Notes", callback_data="cmd_process_notes"),
            ],
            [
                InlineKeyboardButton("🧾 Process Receipts", callback_data="cmd_process_receipts"),
                InlineKeyboardButton("💰 Expense Summary", callback_data="cmd_expense_summary"),
            ],
            [
                InlineKeyboardButton("💳 Process Credit Cards", callback_data="cmd_process_credit_cards"),
                InlineKeyboardButton("📊 Credit Summary", callback_data="cmd_credit_summary"),
            ],
            [

                InlineKeyboardButton("🏷️ Credit Categories", callback_data="cmd_credit_categories"),
            ],
            [
                InlineKeyboardButton("📬 Triage Inbox",     callback_data="cmd_triage"),
                InlineKeyboardButton("📊 Status",           callback_data="cmd_status"),
            ],
            [
                InlineKeyboardButton("⏰ Scheduler Status", callback_data="cmd_scheduler_status"),
                InlineKeyboardButton("❓ Help",             callback_data="cmd_help"),
            ]
        ]
        
        reply_markup = InlineKeyboardMarkup(keyboard)
        
        help_text = (
            "🤖 *AI Agent Commands*\n\n"
            "*Click any button below to execute a command:*\n\n"
            "📧 *Email Commands:*\n"
            "• `/process_emails` - Check Gmail + download receipts\n"
            "• `/triage` - Triage inbox (mark non-important as read)\n\n"
            "📝 *Notes Commands:*\n"
            "• `/process_notes` - Process notes folder\n\n"
            "🧾 *Receipt Commands:*\n"
            "• `/process_receipts` - Process receipts\n"
            "• `/expense_summary` - Get expense summary\n\n"
            "💳 *Credit Card Commands:*\n"
            "• `/process_credit_cards` - Process credit card statements\n"
            "• `/credit_summary_all` - Full summary (all cards)\n"
            "• `/credit_summary_brief` - Quick brief summary\n"
            "• `/credit_categories` - Spending by category\n\n"
            "📊 *System Commands:*\n"
            "• `/status` - Check agent status\n"
            "• `/scheduler_status` - Show scheduled tasks\n"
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
        elif command == "process_credit_cards":
            await self.process_credit_cards_callback(query)
        elif command == "credit_summary":
            await self.credit_summary_callback(query)
        elif command == "credit_details":
            await self.credit_details_callback(query)
        elif command == "credit_categories":
            await self.credit_categories_callback(query)
        elif command == "triage":
            await self.triage_callback(query)
        elif command == "scheduler_status":
            await self.scheduler_status_callback(query)
        else:
            await query.edit_message_text(f"❌ Unknown command: {command}")
    
    async def show_help_callback(self, query):
        """Show help in callback with all buttons"""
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
                InlineKeyboardButton("💳 Process Credit Cards", callback_data="cmd_process_credit_cards"),
                InlineKeyboardButton("📊 Credit Summary", callback_data="cmd_credit_summary"),
            ],
            [
                InlineKeyboardButton("📋 Credit Details", callback_data="cmd_credit_details"),
                InlineKeyboardButton("🏷️ Credit Categories", callback_data="cmd_credit_categories"),
            ],
            [
                InlineKeyboardButton("📬 Triage Inbox",     callback_data="cmd_triage"),
                InlineKeyboardButton("📊 Status",           callback_data="cmd_status"),
            ],
            [
                InlineKeyboardButton("⏰ Scheduler Status", callback_data="cmd_scheduler_status"),
            ],
            [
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
    
    # ========== EXPENSE CALLBACKS ==========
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
    
    # ========== CREDIT CARD CALLBACKS ==========
    async def process_credit_cards_callback(self, query):
        """Handle process credit cards button click"""
        await query.edit_message_text("💳 Processing credit card statements... Please wait.")
        
        try:
            if not hasattr(self.master_agent, 'credit_card_agent') or not self.master_agent.credit_card_agent:
                await query.edit_message_text("❌ Credit card agent not available")
                return
            
            result = self.master_agent.credit_card_agent.process_statements()
            
            if result.get('status') == 'success':
                msg = f"✅ *Credit Card Processing Complete*\n\n"
                msg += f"📊 Months processed: {result.get('months_processed', 0)}\n"
                msg += f"💳 Total transactions: {result.get('total_transactions', 0)}\n"
                msg += f"💰 Total spent (CAD): ${result.get('total_spent_cad', 0):.2f}\n"
                if result.get('total_spent_usd', 0) > 0:
                    msg += f"💰 Total spent (USD): ${result.get('total_spent_usd', 0):.2f}\n"
                
                if result.get('failed_files'):
                    msg += f"\n⚠️ Failed: {len(result.get('failed_files', []))} files"
                
                await query.edit_message_text(msg, parse_mode='Markdown')
            else:
                await query.edit_message_text(f"❌ Error: {result.get('message', 'Unknown error')}")
                
        except Exception as e:
            logger.error(f"Process credit cards callback error: {e}")
            await query.edit_message_text(f"❌ Error: {str(e)}")
    

    async def credit_summary_command(self, update: Update, context: ContextTypes.DEFAULT_TYPE):
        """Handle /credit_summary command"""
        await update.message.reply_text("📊 Fetching credit card summary...")
        
        try:
            if not hasattr(self.master_agent, 'credit_card_agent') or not self.master_agent.credit_card_agent:
                await update.message.reply_text("❌ Credit card agent not available")
                return
            
            # Import the summary module
            from agents.credit_card_summary import CreditCardSummary
            
            # Get the output directory from credit_card_agent
            output_dir = self.master_agent.credit_card_agent.output_dir
            usd_rate = getattr(self.settings, 'credit_cards_usd_to_cad_rate', 1.35)
            
            # Create summary generator and get summary
            summary_generator = CreditCardSummary(output_dir, usd_to_cad_rate=usd_rate)
            summary = summary_generator.get_summary_up_to_date()
            
            # Format and send
            formatted_msg = summary_generator.format_for_telegram(summary)
            await update.message.reply_text(formatted_msg, parse_mode='Markdown')
            
        except Exception as e:
            logger.error(f"Credit summary error: {e}")
            import traceback
            traceback.print_exc()
            await update.message.reply_text(f"❌ Error: {str(e)}")


    async def credit_summary_callback(self, query):
        """Handle credit summary button click"""
        await query.edit_message_text("📊 Fetching credit card summary...")
        
        try:
            if not hasattr(self.master_agent, 'credit_card_agent') or not self.master_agent.credit_card_agent:
                await query.edit_message_text("❌ Credit card agent not available")
                return
            
            from agents.credit_card_summary import CreditCardSummary
            
            output_dir = self.master_agent.credit_card_agent.output_dir
            usd_rate = getattr(self.settings, 'credit_cards_usd_to_cad_rate', 1.35)
            
            summary_generator = CreditCardSummary(output_dir, usd_to_cad_rate=usd_rate)
            summary = summary_generator.get_summary_up_to_date()
            formatted_msg = summary_generator.format_for_telegram(summary)
            
            await query.edit_message_text(formatted_msg, parse_mode='Markdown')
            
        except Exception as e:
            logger.error(f"Credit summary callback error: {e}")
            await query.edit_message_text(f"❌ Error: {str(e)}")
    async def credit_details_callback(self, query):
        """Handle credit details button click"""
        await query.edit_message_text("📋 Fetching credit card details...")
        
        try:
            if not hasattr(self.master_agent, 'credit_card_agent') or not self.master_agent.credit_card_agent:
                await query.edit_message_text("❌ Credit card agent not available")
                return
            
            from datetime import datetime
            now = datetime.now()
            details_file = self.master_agent.credit_card_agent.output_dir / f"credit_details_{now.year}_{now.month:02d}.csv"
            
            if details_file.exists():
                import csv
                transactions = []
                with open(details_file, 'r', encoding='utf-8') as f:
                    reader = csv.DictReader(f)
                    for i, row in enumerate(reader):
                        if i < 15:
                            transactions.append(row)
                        else:
                            break
                
                if transactions:
                    msg = f"📋 *Credit Card Details - {now.year}/{now.month:02d}*\n\n"
                    for tx in transactions[:15]:
                        msg += f"📅 {tx['date']} | *{tx['merchant']}*\n"
                        msg += f"   💰 ${tx['amount']} ({tx['currency']}) | 🏷️ {tx['category']}\n"
                        msg += f"   💳 {tx['bank']}\n\n"
                    
                    msg += f"\n📁 Full details: `credit_details_{now.year}_{now.month:02d}.csv`"
                    await query.edit_message_text(msg, parse_mode='Markdown')
                else:
                    await query.edit_message_text(f"📋 No transaction details found for {now.year}-{now.month:02d}")
            else:
                await query.edit_message_text(f"📋 No details file found. Run /process_credit_cards first.")
                
        except Exception as e:
            logger.error(f"Credit details callback error: {e}")
            await query.edit_message_text(f"❌ Error: {str(e)}")
    
    async def credit_categories_callback(self, query):
        """Handle credit categories button click"""
        await query.edit_message_text("🏷️ Analyzing spending by category...")
        
        try:
            if not hasattr(self.master_agent, 'credit_card_agent') or not self.master_agent.credit_card_agent:
                await query.edit_message_text("❌ Credit card agent not available")
                return
            
            from datetime import datetime
            now = datetime.now()
            details_file = self.master_agent.credit_card_agent.output_dir / f"credit_details_{now.year}_{now.month:02d}.csv"
            
            if details_file.exists():
                import csv
                categories = {}
                bank_categories = {}
                
                with open(details_file, 'r', encoding='utf-8') as f:
                    reader = csv.DictReader(f)
                    for row in reader:
                        category = row['category']
                        amount = float(row['amount'])
                        bank = row['bank']
                        
                        categories[category] = categories.get(category, 0) + amount
                        
                        if bank not in bank_categories:
                            bank_categories[bank] = {}
                        bank_categories[bank][category] = bank_categories[bank].get(category, 0) + amount
                
                if categories:
                    msg = f"🏷️ *Spending by Category - {now.year}/{now.month:02d}*\n\n"
                    
                    msg += "*Overall:*\n"
                    sorted_cats = sorted(categories.items(), key=lambda x: x[1], reverse=True)
                    for cat, amt in sorted_cats[:5]:
                        msg += f"  • {cat}: ${amt:.2f}\n"
                    
                    msg += "\n*By Bank:*\n"
                    for bank, cats in bank_categories.items():
                        if cats:
                            top_cat = max(cats.items(), key=lambda x: x[1])
                            msg += f"  • *{bank}*: Top {top_cat[0]} (${top_cat[1]:.2f})\n"
                    
                    await query.edit_message_text(msg, parse_mode='Markdown')
                else:
                    await query.edit_message_text(f"🏷️ No category data found")
            else:
                await query.edit_message_text(f"🏷️ No data found. Run /process_credit_cards first.")
                
        except Exception as e:
            logger.error(f"Credit categories callback error: {e}")
            await query.edit_message_text(f"❌ Error: {str(e)}")
    
    # ========== SCHEDULER CALLBACKS ==========
    async def scheduler_status_callback(self, query):
        """Handle scheduler status button click"""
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
        
        await query.edit_message_text(msg, parse_mode='Markdown')
    
    # ========== REGULAR COMMAND HANDLERS ==========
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
                f"  • Expenses: {'✅' if status['agents'].get('expenses') else '❌'}\n"
                f"  • Credit Cards: {'✅' if status['agents'].get('credit_cards') else '❌'}\n\n"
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
    
    async def process_credit_cards_command(self, update: Update, context: ContextTypes.DEFAULT_TYPE):
        """Handle /process_credit_cards command"""
        await update.message.reply_text("💳 Processing credit card statements... Please wait.")
        
        try:
            if not hasattr(self.master_agent, 'credit_card_agent') or not self.master_agent.credit_card_agent:
                await update.message.reply_text("❌ Credit card agent not available")
                return
            
            result = self.master_agent.credit_card_agent.process_statements()
            
            if result.get('status') == 'success':
                msg = f"✅ *Credit Card Processing Complete*\n\n"
                msg += f"📊 Months processed: {result.get('months_processed', 0)}\n"
                msg += f"💳 Total transactions: {result.get('total_transactions', 0)}\n"
                msg += f"💰 Total spent (CAD): ${result.get('total_spent_cad', 0):.2f}\n"
                if result.get('total_spent_usd', 0) > 0:
                    msg += f"💰 Total spent (USD): ${result.get('total_spent_usd', 0):.2f}\n"
                
                if result.get('failed_files'):
                    msg += f"\n⚠️ Failed: {len(result.get('failed_files', []))} files"
                
                await update.message.reply_text(msg, parse_mode='Markdown')
            else:
                await update.message.reply_text(f"❌ Error: {result.get('message', 'Unknown error')}")
                
        except Exception as e:
            logger.error(f"Process credit cards error: {e}")
            await update.message.reply_text(f"❌ Error: {str(e)}")
    
    async def credit_summary_command(self, update: Update, context: ContextTypes.DEFAULT_TYPE):
        """Handle /credit_summary command"""
        await update.message.reply_text("📊 Fetching credit card summary...")
        
        try:
            if not hasattr(self.master_agent, 'credit_card_agent') or not self.master_agent.credit_card_agent:
                await update.message.reply_text("❌ Credit card agent not available")
                return
            
            from datetime import datetime
            now = datetime.now()
            summary = self.master_agent.credit_card_agent.get_summary(now.year, now.month)
            
            if summary.get('status') == 'success':
                data = summary.get('data', [])
                if not data:
                    await update.message.reply_text(f"📊 No credit card data for {now.year}-{now.month:02d}")
                    return
                
                msg = f"💳 *Credit Card Summary - {now.year}/{now.month:02d}*\n\n"
                
                for row in data:
                    msg += f"*{row['bank']}* ({row['currency']})\n"
                    msg += f"  💰 Net Spent: ${row['net_spent']:.2f}\n"
                    msg += f"  💳 Charges: ${row['total_charges']:.2f}\n"
                    msg += f"  📊 Transactions: {row['transaction_count']}\n"
                    msg += f"  🏷️ Top: {row['top_category']} / {row['top_merchant']}\n\n"
                
                await update.message.reply_text(msg, parse_mode='Markdown')
            else:
                await update.message.reply_text(f"📊 {summary.get('message', 'No data available')}")
                
        except Exception as e:
            logger.error(f"Credit summary error: {e}")
            await update.message.reply_text(f"❌ Error: {str(e)}")
    
    async def credit_details_command(self, update: Update, context: ContextTypes.DEFAULT_TYPE):
        """Handle /credit_details command"""
        await update.message.reply_text("📋 Fetching credit card details...")
        
        try:
            if not hasattr(self.master_agent, 'credit_card_agent') or not self.master_agent.credit_card_agent:
                await update.message.reply_text("❌ Credit card agent not available")
                return
            
            from datetime import datetime
            now = datetime.now()
            details_file = self.master_agent.credit_card_agent.output_dir / f"credit_details_{now.year}_{now.month:02d}.csv"
            
            if details_file.exists():
                import csv
                transactions = []
                with open(details_file, 'r', encoding='utf-8') as f:
                    reader = csv.DictReader(f)
                    for i, row in enumerate(reader):
                        if i < 15:
                            transactions.append(row)
                        else:
                            break
                
                if transactions:
                    msg = f"📋 *Credit Card Details - {now.year}/{now.month:02d}*\n\n"
                    for tx in transactions[:15]:
                        msg += f"📅 {tx['date']} | *{tx['merchant']}*\n"
                        msg += f"   💰 ${tx['amount']} ({tx['currency']}) | 🏷️ {tx['category']}\n"
                        msg += f"   💳 {tx['bank']}\n\n"
                    
                    msg += f"\n📁 Full details: `credit_details_{now.year}_{now.month:02d}.csv`"
                    await update.message.reply_text(msg, parse_mode='Markdown')
                else:
                    await update.message.reply_text(f"📋 No transaction details found for {now.year}-{now.month:02d}")
            else:
                await update.message.reply_text(f"📋 No details file found. Run /process_credit_cards first.")
                
        except Exception as e:
            logger.error(f"Credit details error: {e}")
            await update.message.reply_text(f"❌ Error: {str(e)}")
    
    async def credit_categories_command(self, update: Update, context: ContextTypes.DEFAULT_TYPE):
        """Handle /credit_categories command"""
        await update.message.reply_text("🏷️ Analyzing spending by category...")
        
        try:
            if not hasattr(self.master_agent, 'credit_card_agent') or not self.master_agent.credit_card_agent:
                await update.message.reply_text("❌ Credit card agent not available")
                return
            
            from datetime import datetime
            now = datetime.now()
            details_file = self.master_agent.credit_card_agent.output_dir / f"credit_details_{now.year}_{now.month:02d}.csv"
            
            if details_file.exists():
                import csv
                categories = {}
                bank_categories = {}
                
                with open(details_file, 'r', encoding='utf-8') as f:
                    reader = csv.DictReader(f)
                    for row in reader:
                        category = row['category']
                        amount = float(row['amount'])
                        bank = row['bank']
                        
                        categories[category] = categories.get(category, 0) + amount
                        
                        if bank not in bank_categories:
                            bank_categories[bank] = {}
                        bank_categories[bank][category] = bank_categories[bank].get(category, 0) + amount
                
                if categories:
                    msg = f"🏷️ *Spending by Category - {now.year}/{now.month:02d}*\n\n"
                    
                    msg += "*Overall:*\n"
                    sorted_cats = sorted(categories.items(), key=lambda x: x[1], reverse=True)
                    for cat, amt in sorted_cats[:5]:
                        msg += f"  • {cat}: ${amt:.2f}\n"
                    
                    msg += "\n*By Bank:*\n"
                    for bank, cats in bank_categories.items():
                        if cats:
                            top_cat = max(cats.items(), key=lambda x: x[1])
                            msg += f"  • *{bank}*: Top {top_cat[0]} (${top_cat[1]:.2f})\n"
                    
                    await update.message.reply_text(msg, parse_mode='Markdown')
                else:
                    await update.message.reply_text(f"🏷️ No category data found")
            else:
                await update.message.reply_text(f"🏷️ No data found. Run /process_credit_cards first.")
                
        except Exception as e:
            logger.error(f"Credit categories error: {e}")
            await update.message.reply_text(f"❌ Error: {str(e)}")
    
    # ========== SCHEDULER COMMAND HANDLERS ==========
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
            
            tasks = self.master_agent.scheduler.tasks
            for task in tasks:
                if task['name'] == task_name:
                    task['enabled'] = True
                    await update.message.reply_text(f"✅ Enabled scheduled task: {task_name}")
                    return
            
            await update.message.reply_text(f"❌ Task '{task_name}' not found")
            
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
            
            tasks = self.master_agent.scheduler.tasks
            for task in tasks:
                if task['name'] == task_name:
                    task['enabled'] = False
                    await update.message.reply_text(f"✅ Disabled scheduled task: {task_name}")
                    return
            
            await update.message.reply_text(f"❌ Task '{task_name}' not found")
            
        except Exception as e:
            logger.error(f"Scheduler disable error: {e}")
            await update.message.reply_text(f"❌ Error: {str(e)}")
    
    # ========== TRIAGE COMMAND HANDLERS ==========

    def _fmt_triage(self, result: dict) -> str:
        """Format triage result for Telegram."""
        if result.get("status") == "error":
            return "\u274c *Triage error*\n" + result.get("message", "")
        if result.get("status") == "skipped":
            return "\u23ed\ufe0f Triage already running \u2014 skipped."
        dry   = result.get("dry_run", False)
        lines = [
            "\U0001f4ec *Inbox Triage Complete*",
            "",
            f"\U0001f4e7 Scanned: {result.get('scanned', 0)}",
            f"\U0001f6e1\ufe0f Protected (kept): {result.get('filtered_out', 0)}",
            f"\u2705 Important: {result.get('important', 0)}",
            f"\U0001f5d1\ufe0f Marked read: {result.get('marked_read', 0)}",
        ]
        if dry:
            lines.append("_Dry-run \u2014 no changes made_")
        return "\n".join(lines)

    async def triage_command(self, update: Update, context: ContextTypes.DEFAULT_TYPE):
        """Handle /triage command — run inbox triage immediately."""
        await update.message.reply_text("📬 Running inbox triage... Please wait.")
        try:
            result = self.master_agent.run_triage_now()
            await update.message.reply_text(self._fmt_triage(result), parse_mode="Markdown")
        except Exception as e:
            logger.error(f"Triage command error: {e}")
            await update.message.reply_text(f"❌ Error: {str(e)}")

    async def triage_callback(self, query):
        """Handle triage button callback."""
        await query.edit_message_text("📬 Running inbox triage... Please wait.")
        try:
            result = self.master_agent.run_triage_now()
            await query.edit_message_text(self._fmt_triage(result), parse_mode="Markdown")
        except Exception as e:
            logger.error(f"Triage callback error: {e}")
            await query.edit_message_text(f"❌ Error: {str(e)}")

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

    async def credit_summary_all_command(self, update: Update, context: ContextTypes.DEFAULT_TYPE):
        """Handle /credit_summary_all command"""
        await update.message.reply_text("📊 Generating credit card summary...")
        
        try:
            if not hasattr(self.master_agent, 'credit_card_agent') or not self.master_agent.credit_card_agent:
                await update.message.reply_text("❌ Credit card agent not available")
                return
            
            # Parse optional year/month from command
            year = None
            month = None
            if context.args and len(context.args) >= 1:
                parts = context.args[0].split('_')
                if len(parts) == 2:
                    year = int(parts[0])
                    month = int(parts[1])
            
            from .credit_card_summary import CreditCardSummary
            usd_rate = getattr(self.settings, 'credit_cards_usd_to_cad_rate', 1.35)
            summary_generator = CreditCardSummary(self.master_agent.credit_card_agent.output_dir, usd_to_cad_rate=usd_rate)
            
            summary = summary_generator.get_summary_up_to_date(year, month)
            formatted_msg = summary_generator.format_for_telegram(summary)
            
            await update.message.reply_text(formatted_msg, parse_mode='Markdown')
            
            # Also export to file
            if summary.get('status') == 'success':
                export_path = summary_generator.export_summary(summary)
                await update.message.reply_text(f"📁 Summary exported to: `{export_path.name}`", parse_mode='Markdown')
            
        except Exception as e:
            logger.error(f"Credit summary error: {e}")
            await update.message.reply_text(f"❌ Error: {str(e)}")

    async def credit_summary_brief_command(self, update: Update, context: ContextTypes.DEFAULT_TYPE):
        """Handle /credit_summary_brief command - compact version"""
        await update.message.reply_text("📊 Fetching brief summary...")
        
        try:
            if not hasattr(self.master_agent, 'credit_card_agent') or not self.master_agent.credit_card_agent:
                await update.message.reply_text("❌ Credit card agent not available")
                return
            
            from .credit_card_summary import CreditCardSummary
            usd_rate = getattr(self.settings, 'credit_cards_usd_to_cad_rate', 1.35)
            summary_generator = CreditCardSummary(self.master_agent.credit_card_agent.output_dir, usd_to_cad_rate=usd_rate)
            
            summary = summary_generator.get_summary_up_to_date()
            formatted_msg = summary_generator.format_brief_for_telegram(summary)
            
            await update.message.reply_text(formatted_msg, parse_mode='Markdown')
            
        except Exception as e:
            logger.error(f"Credit summary brief error: {e}")
            await update.message.reply_text(f"❌ Error: {str(e)}")
# IMPORTANT: Add this at the end of the file to export the class
__all__ = ['TelegramAgent']