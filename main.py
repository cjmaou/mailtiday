#!/usr/bin/env python3
import sys
import time
from pathlib import Path
from src.core.agent import AIAgent
from src.core.config import config
from src.utils.logger import get_logger

logger = get_logger(__name__)

def interactive_mode():
    """Interactive CLI for the AI agent"""
    agent = AIAgent()
    
    print("\n🤖 AI Agent System Started")
    print(f"📁 Notes folder: {config.notes_input}")
    print(f"📁 Output folder: {config.notes_output}")
    print(f"📁 Receipts folder: {config.receipts_folder}")
    print(f"📧 Email auto-marking: {"ON" if config.mark_non_important else "OFF"}")
    
    while True:
        print("\n" + "="*50)
        print("Available modules:")
        modules = agent.list_modules()
        for i, module in enumerate(modules, 1):
            print(f"  {i}. {module}")
        print("  a. Run ALL modules")
        print("  q. Quit")
        
        choice = input("\nSelect option: ").strip().lower()
        
        if choice == "q":
            print("Goodbye!")
            break
        elif choice == "a":
            print("\nRunning all modules...")
            results = agent.run_all()
            for name, result in results.items():
                print(f"\n✅ {name}: {result}")
        elif choice.isdigit():
            idx = int(choice) - 1
            if 0 <= idx < len(modules):
                print(f"\nRunning {modules[idx]}...")
                result = agent.run_module(modules[idx])
                print(f"Result: {result}")
            else:
                print("Invalid module number")
        else:
            print("Invalid choice")

def watch_mode():
    """Watch folders and process automatically"""
    agent = AIAgent()
    logger.info("Starting watch mode...")
    
    from watchdog.observers import Observer
    from watchdog.events import FileSystemEventHandler
    
    class NotesHandler(FileSystemEventHandler):
        def on_created(self, event):
            if not event.is_directory:
                logger.info(f"New note detected: {event.src_path}")
                agent.run_module("Notes Processor")
    
    class ReceiptsHandler(FileSystemEventHandler):
        def on_created(self, event):
            if not event.is_directory:
                logger.info(f"New receipt detected: {event.src_path}")
                agent.run_module("Expense Tracker")
    
    # Setup watchers
    observer = Observer()
    observer.schedule(NotesHandler(), str(config.notes_input), recursive=False)
    observer.schedule(ReceiptsHandler(), str(config.receipts_folder), recursive=False)
    observer.start()
    
    logger.info(f"Watching {config.notes_input} and {config.receipts_folder}")
    
    try:
        while True:
            time.sleep(1)
    except KeyboardInterrupt:
        observer.stop()
    observer.join()

if __name__ == "__main__":
    if len(sys.argv) > 1 and sys.argv[1] == "--watch":
        watch_mode()
    else:
        interactive_mode()

