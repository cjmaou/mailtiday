# ai_agent/agents/notes_agent.py
import os
import json
from pathlib import Path
from typing import List, Dict, Any
import logging
from datetime import datetime

logger = logging.getLogger(__name__)

class NotesAgent:
    """Agent for processing and summarizing notes"""
    
    def __init__(self, settings, llm_client):
        self.settings = settings
        self.llm_client = llm_client
        self.input_dir = Path(settings.notes_input_dir)
        self.output_dir = Path(settings.notes_output_dir)
        
        # Create directories if they don't exist
        self.input_dir.mkdir(parents=True, exist_ok=True)
        self.output_dir.mkdir(parents=True, exist_ok=True)
        
        logger.info(f"NotesAgent initialized with input_dir: {self.input_dir}")
    
    def process_notes(self) -> Dict[str, Any]:
        """Process all notes in the input folder"""
        try:
            notes = self._read_notes()
            
            if not notes:
                return {
                    "status": "no_notes", 
                    "message": "No notes found in directory",
                    "processed": 0
                }
            
            logger.info(f"Found {len(notes)} notes to process")
            
            # Summarize and reorganize notes
            summarized = self._summarize_notes(notes)
            organized = self._reorganize_notes(summarized)
            
            # Save output
            output_file = self._save_output(organized)
            
            return {
                "status": "success",
                "notes_processed": len(notes),
                "output_file": str(output_file),
                "message": f"Successfully processed {len(notes)} notes",
                "summary": organized.get("master_summary", "Summary generated")
            }
            
        except Exception as e:
            logger.error(f"Error processing notes: {e}")
            return {
                "status": "error",
                "message": str(e),
                "notes_processed": 0
            }
    
    def _read_notes(self) -> List[Dict[str, Any]]:
        """Read all notes from input directory"""
        notes = []
        
        # Supported file extensions
        extensions = ['.txt', '.md', '.json', '.rst', '.org']
        
        for file_path in self.input_dir.iterdir():
            if file_path.is_file() and file_path.suffix.lower() in extensions:
                try:
                    with open(file_path, 'r', encoding='utf-8') as f:
                        content = f.read()
                    
                    if content.strip():  # Only add non-empty files
                        notes.append({
                            "filename": file_path.name,
                            "content": content,
                            "type": file_path.suffix[1:],
                            "size": len(content),
                            "modified": datetime.fromtimestamp(file_path.stat().st_mtime).isoformat()
                        })
                        logger.info(f"Read note: {file_path.name}")
                except Exception as e:
                    logger.error(f"Error reading file {file_path.name}: {e}")
        
        return notes
    
    def _summarize_notes(self, notes: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
        """Summarize each note using LLM"""
        summarized_notes = []
        
        for idx, note in enumerate(notes, 1):
            logger.info(f"Summarizing note {idx}/{len(notes)}: {note['filename']}")
            
            # Truncate content if too long (LLM context limit)
            content = note['content']
            if len(content) > 3000:
                content = content[:3000] + "...\n[Content truncated due to length]"
            
            prompt = f"""Please analyze and summarize the following note. Extract key information and organize it.

Note content:
{content}

Provide a response in the following JSON format:
{{
    "summary": "A concise 2-3 sentence summary of the note",
    "key_points": ["point 1", "point 2", "point 3"],
    "action_items": ["action 1", "action 2"],
    "category": "one of: personal, work, ideas, tasks, reference, other",
    "tags": ["tag1", "tag2"],
    "sentiment": "positive/neutral/negative"
}}

If the note doesn't contain certain information, use empty lists or null values.
"""
            
            try:
                response = self.llm_client.generate(prompt)
                
                # Try to parse JSON from response
                summary_data = self._parse_llm_response(response)
                
                # Merge original note with summary
                summarized_note = {
                    **note,
                    "summary": summary_data.get("summary", "Summary not available"),
                    "key_points": summary_data.get("key_points", []),
                    "action_items": summary_data.get("action_items", []),
                    "category": summary_data.get("category", "other"),
                    "tags": summary_data.get("tags", []),
                    "sentiment": summary_data.get("sentiment", "neutral")
                }
                
                summarized_notes.append(summarized_note)
                logger.info(f"Successfully summarized: {note['filename']}")
                
            except Exception as e:
                logger.error(f"Error summarizing {note['filename']}: {e}")
                # Add note with error indication
                summarized_note = {
                    **note,
                    "summary": f"Error during summarization: {str(e)}",
                    "key_points": [],
                    "action_items": [],
                    "category": "error",
                    "tags": [],
                    "sentiment": "neutral"
                }
                summarized_notes.append(summarized_note)
        
        return summarized_notes
    
    def _parse_llm_response(self, response: str) -> Dict[str, Any]:
        """Parse LLM response to extract JSON"""
        try:
            # Try to find JSON in the response
            start_idx = response.find('{')
            end_idx = response.rfind('}') + 1
            
            if start_idx != -1 and end_idx != 0:
                json_str = response[start_idx:end_idx]
                return json.loads(json_str)
            else:
                # If no JSON found, return default structure
                return {
                    "summary": response[:200] if response else "No summary available",
                    "key_points": [],
                    "action_items": [],
                    "category": "other",
                    "tags": [],
                    "sentiment": "neutral"
                }
        except json.JSONDecodeError:
            # If JSON parsing fails, return text as summary
            return {
                "summary": response[:200] if response else "Summary parsing failed",
                "key_points": [],
                "action_items": [],
                "category": "other",
                "tags": [],
                "sentiment": "neutral"
            }
    
    def _reorganize_notes(self, summarized_notes: List[Dict[str, Any]]) -> Dict[str, Any]:
        """Reorganize notes by category and create master summary"""
        categories = {}
        
        for note in summarized_notes:
            category = note.get('category', 'uncategorized')
            if category not in categories:
                categories[category] = []
            categories[category].append(note)
        
        # Create master summary
        master_prompt = f"""Based on the following categorized notes, create a comprehensive master summary.

Total notes: {len(summarized_notes)}
Categories: {', '.join(categories.keys())}

Notes summary:
"""
        # Add brief info about each note
        for category, notes in categories.items():
            master_prompt += f"\n{category.upper()} ({len(notes)} notes):\n"
            for note in notes[:3]:  # Limit to first 3 notes per category
                master_prompt += f"  - {note['filename']}: {note.get('summary', 'No summary')[:100]}...\n"
        
        master_prompt += """
Provide a JSON response with:
{
    "master_summary": "Overall summary of all notes, key themes, and patterns",
    "category_summaries": {
        "category_name": "Brief summary of this category"
    },
    "all_action_items": ["action1", "action2"],
    "recommendations": ["recommendation1", "recommendation2"]
}
"""
        
        try:
            response = self.llm_client.generate(master_prompt)
            master_data = self._parse_llm_response(response)
            
            master_summary = master_data.get("master_summary", "Master summary generated successfully")
            category_summaries = master_data.get("category_summaries", {})
            all_action_items = master_data.get("all_action_items", [])
            recommendations = master_data.get("recommendations", [])
            
        except Exception as e:
            logger.error(f"Error creating master summary: {e}")
            master_summary = f"Processed {len(summarized_notes)} notes across {len(categories)} categories"
            category_summaries = {}
            all_action_items = []
            recommendations = []
        
        return {
            "categories": categories,
            "master_summary": master_summary,
            "category_summaries": category_summaries,
            "all_action_items": all_action_items,
            "recommendations": recommendations,
            "total_notes": len(summarized_notes),
            "processed_date": datetime.now().isoformat(),
            "input_directory": str(self.input_dir),
            "output_directory": str(self.output_dir)
        }
    
    def _save_output(self, organized: Dict[str, Any]) -> Path:
        """Save organized notes to output directory"""
        timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        
        # Save as JSON
        json_file = self.output_dir / f"organized_notes_{timestamp}.json"
        with open(json_file, 'w', encoding='utf-8') as f:
            json.dump(organized, f, indent=2, ensure_ascii=False, default=str)
        logger.info(f"Saved JSON output to {json_file}")
        
        # Save as Markdown for readability
        md_file = self.output_dir / f"summary_{timestamp}.md"
        with open(md_file, 'w', encoding='utf-8') as f:
            f.write(f"# Notes Summary and Organization\n\n")
            f.write(f"**Generated:** {organized['processed_date']}\n")
            f.write(f"**Total Notes:** {organized['total_notes']}\n")
            f.write(f"**Categories:** {', '.join(organized['categories'].keys())}\n\n")
            
            f.write("## Master Summary\n\n")
            f.write(f"{organized['master_summary']}\n\n")
            
            if organized.get('all_action_items'):
                f.write("## All Action Items\n\n")
                for item in organized['all_action_items']:
                    f.write(f"- [ ] {item}\n")
                f.write("\n")
            
            if organized.get('recommendations'):
                f.write("## Recommendations\n\n")
                for rec in organized['recommendations']:
                    f.write(f"- {rec}\n")
                f.write("\n")
            
            f.write("## Notes by Category\n\n")
            for category, notes in organized['categories'].items():
                f.write(f"### {category.upper()} ({len(notes)} notes)\n\n")
                
                for note in notes:
                    f.write(f"#### 📄 {note['filename']}\n\n")
                    f.write(f"**Summary:** {note.get('summary', 'No summary')}\n\n")
                    
                    if note.get('key_points'):
                        f.write("**Key Points:**\n")
                        for point in note['key_points'][:5]:  # Limit to 5 points
                            f.write(f"- {point}\n")
                        f.write("\n")
                    
                    if note.get('action_items'):
                        f.write("**Action Items:**\n")
                        for action in note['action_items'][:3]:  # Limit to 3 actions
                            f.write(f"- [ ] {action}\n")
                        f.write("\n")
                    
                    if note.get('tags'):
                        f.write(f"**Tags:** {', '.join(note['tags'][:5])}\n\n")
                    
                    f.write("---\n\n")
        
        logger.info(f"Saved Markdown output to {md_file}")
        
        # Also save a simple text summary
        txt_file = self.output_dir / f"quick_summary_{timestamp}.txt"
        with open(txt_file, 'w', encoding='utf-8') as f:
            f.write(f"Notes Processing Summary\n")
            f.write(f"=" * 50 + "\n\n")
            f.write(f"Date: {organized['processed_date']}\n")
            f.write(f"Notes Processed: {organized['total_notes']}\n")
            f.write(f"Categories: {', '.join(organized['categories'].keys())}\n\n")
            f.write(f"Master Summary:\n{organized['master_summary']}\n\n")
            
            if organized.get('all_action_items'):
                f.write(f"Action Items ({len(organized['all_action_items'])}):\n")
                for item in organized['all_action_items']:
                    f.write(f"  - {item}\n")
        
        logger.info(f"Saved text summary to {txt_file}")
        
        return json_file
    
    def get_note_stats(self) -> Dict[str, Any]:
        """Get statistics about notes in the input directory"""
        notes = self._read_notes()
        
        if not notes:
            return {"total_notes": 0, "message": "No notes found"}
        
        total_size = sum(note['size'] for note in notes)
        file_types = {}
        
        for note in notes:
            file_type = note['type']
            file_types[file_type] = file_types.get(file_type, 0) + 1
        
        return {
            "total_notes": len(notes),
            "total_size_kb": total_size / 1024,
            "file_types": file_types,
            "oldest_note": min(n['modified'] for n in notes),
            "newest_note": max(n['modified'] for n in notes)
        }

# Export the class
__all__ = ['NotesAgent']