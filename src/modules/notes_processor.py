from pathlib import Path
from datetime import datetime
from .base_module import BaseModule
from src.core.config import config

class NotesProcessor(BaseModule):
    def name(self) -> str:
        return "Notes Processor"
    
    def _read_note(self, filepath: Path) -> str:
        """Read note content"""
        try:
            with open(filepath, "r", encoding="utf-8") as f:
                return f.read()
        except Exception as e:
            print(f"Error reading {filepath}: {e}")
            return ""
    
    def _summarize_note(self, content: str, filename: str) -> str:
        """Use LLM to summarize and reorganize note"""
        prompt = f"""Summarize and reorganize this note into clear, actionable sections.

Filename: {filename}

Content:
{content[:3000]}  # Limit to 3000 chars for performance

Please provide output in this format:
# SUMMARY
[One paragraph summary]

# KEY POINTS
- Point 1
- Point 2

# ACTION ITEMS
- Action 1
- Action 2

# ADDITIONAL NOTES
[Any important details not covered]

Output:"""
        
        return self.llm.generate(prompt)
    
    def process(self) -> dict:
        """Process all notes in input folder"""
        processed_files = []
        errors = []
        
        for filepath in config.notes_input.glob("*.*"):
            if filepath.suffix.lower() in [".txt", ".md", ".json", ".rst"]:
                content = self._read_note(filepath)
                if content:
                    summary = self._summarize_note(content, filepath.name)
                    
                    # Save to output folder
                    output_file = config.notes_output / f"{filepath.stem}_summarized_{datetime.now().strftime("%Y%m%d")}.md"
                    with open(output_file, "w", encoding="utf-8") as f:
                        f.write(f"# Original: {filepath.name}\n")
                        f.write(f"# Processed: {datetime.now()}\n\n")
                        f.write(summary)
                    
                    processed_files.append(str(output_file))
                else:
                    errors.append(f"Empty or unreadable: {filepath.name}")
        
        return {
            "success": len(errors) == 0,
            "processed_count": len(processed_files),
            "files": processed_files,
            "errors": errors
        }

