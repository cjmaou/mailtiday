# ai_agent/utils/file_utils.py
import os
import shutil
import json
import yaml
from pathlib import Path
from typing import List, Dict, Any, Optional, Union
from datetime import datetime
import hashlib
import logging

logger = logging.getLogger(__name__)

class FileManager:
    """Utility class for file operations"""
    
    def __init__(self, base_path: Union[str, Path] = None):
        self.base_path = Path(base_path) if base_path else Path.cwd()
    
    def ensure_directory(self, directory_path: Union[str, Path]) -> Path:
        """Ensure directory exists, create if it doesn't"""
        path = Path(directory_path)
        path.mkdir(parents=True, exist_ok=True)
        return path
    
    def read_text_file(self, file_path: Union[str, Path], encoding: str = 'utf-8') -> str:
        """Read text file content"""
        path = Path(file_path)
        if not path.exists():
            raise FileNotFoundError(f"File not found: {file_path}")
        
        try:
            with open(path, 'r', encoding=encoding) as f:
                return f.read()
        except Exception as e:
            logger.error(f"Error reading file {file_path}: {e}")
            raise
    
    def write_text_file(self, file_path: Union[str, Path], content: str, 
                       encoding: str = 'utf-8') -> Path:
        """Write content to text file"""
        path = Path(file_path)
        self.ensure_directory(path.parent)
        
        try:
            with open(path, 'w', encoding=encoding) as f:
                f.write(content)
            logger.info(f"File written: {path}")
            return path
        except Exception as e:
            logger.error(f"Error writing file {file_path}: {e}")
            raise
    
    def read_json_file(self, file_path: Union[str, Path]) -> Dict[str, Any]:
        """Read JSON file"""
        content = self.read_text_file(file_path)
        try:
            return json.loads(content)
        except json.JSONDecodeError as e:
            logger.error(f"Error parsing JSON from {file_path}: {e}")
            raise
    
    def write_json_file(self, file_path: Union[str, Path], data: Dict[str, Any],
                       indent: int = 2) -> Path:
        """Write data to JSON file"""
        content = json.dumps(data, indent=indent, ensure_ascii=False)
        return self.write_text_file(file_path, content)
    
    def read_yaml_file(self, file_path: Union[str, Path]) -> Dict[str, Any]:
        """Read YAML file"""
        content = self.read_text_file(file_path)
        try:
            return yaml.safe_load(content)
        except yaml.YAMLError as e:
            logger.error(f"Error parsing YAML from {file_path}: {e}")
            raise
    
    def write_yaml_file(self, file_path: Union[str, Path], data: Dict[str, Any]) -> Path:
        """Write data to YAML file"""
        content = yaml.dump(data, default_flow_style=False, allow_unicode=True)
        return self.write_text_file(file_path, content)
    
    def list_files(self, directory: Union[str, Path], 
                  pattern: str = "*", 
                  recursive: bool = False) -> List[Path]:
        """List files in directory matching pattern"""
        directory_path = Path(directory)
        if not directory_path.exists():
            return []
        
        if recursive:
            return list(directory_path.rglob(pattern))
        else:
            return list(directory_path.glob(pattern))
    
    def get_file_info(self, file_path: Union[str, Path]) -> Dict[str, Any]:
        """Get file information"""
        path = Path(file_path)
        if not path.exists():
            return {}
        
        stat = path.stat()
        
        return {
            "name": path.name,
            "stem": path.stem,
            "suffix": path.suffix,
            "parent": str(path.parent),
            "size_bytes": stat.st_size,
            "size_mb": stat.st_size / (1024 * 1024),
            "created": datetime.fromtimestamp(stat.st_ctime),
            "modified": datetime.fromtimestamp(stat.st_mtime),
            "is_file": path.is_file(),
            "is_dir": path.is_dir(),
            "absolute_path": str(path.absolute())
        }
    
    def copy_file(self, source: Union[str, Path], destination: Union[str, Path],
                 overwrite: bool = False) -> Path:
        """Copy file from source to destination"""
        source_path = Path(source)
        dest_path = Path(destination)
        
        if not source_path.exists():
            raise FileNotFoundError(f"Source file not found: {source}")
        
        if dest_path.exists() and not overwrite:
            raise FileExistsError(f"Destination file exists: {destination}")
        
        self.ensure_directory(dest_path.parent)
        
        try:
            shutil.copy2(source_path, dest_path)
            logger.info(f"File copied: {source} -> {destination}")
            return dest_path
        except Exception as e:
            logger.error(f"Error copying file: {e}")
            raise
    
    def move_file(self, source: Union[str, Path], destination: Union[str, Path],
                 overwrite: bool = False) -> Path:
        """Move file from source to destination"""
        source_path = Path(source)
        dest_path = Path(destination)
        
        if not source_path.exists():
            raise FileNotFoundError(f"Source file not found: {source}")
        
        if dest_path.exists() and not overwrite:
            raise FileExistsError(f"Destination file exists: {destination}")
        
        self.ensure_directory(dest_path.parent)
        
        try:
            shutil.move(str(source_path), str(dest_path))
            logger.info(f"File moved: {source} -> {destination}")
            return dest_path
        except Exception as e:
            logger.error(f"Error moving file: {e}")
            raise
    
    def delete_file(self, file_path: Union[str, Path], safe: bool = True) -> bool:
        """Delete file"""
        path = Path(file_path)
        
        if not path.exists():
            if not safe:
                raise FileNotFoundError(f"File not found: {file_path}")
            return False
        
        try:
            path.unlink()
            logger.info(f"File deleted: {file_path}")
            return True
        except Exception as e:
            logger.error(f"Error deleting file: {e}")
            raise
    
    def get_file_hash(self, file_path: Union[str, Path], algorithm: str = 'md5') -> str:
        """Calculate file hash"""
        path = Path(file_path)
        if not path.exists():
            raise FileNotFoundError(f"File not found: {file_path}")
        
        hash_func = hashlib.new(algorithm)
        
        try:
            with open(path, 'rb') as f:
                for chunk in iter(lambda: f.read(4096), b""):
                    hash_func.update(chunk)
            return hash_func.hexdigest()
        except Exception as e:
            logger.error(f"Error calculating hash: {e}")
            raise
    
    def backup_file(self, file_path: Union[str, Path], backup_dir: Union[str, Path] = None) -> Path:
        """Create backup of file"""
        source_path = Path(file_path)
        
        if not source_path.exists():
            raise FileNotFoundError(f"File not found: {file_path}")
        
        if backup_dir is None:
            backup_dir = source_path.parent / "backups"
        
        backup_path = Path(backup_dir)
        self.ensure_directory(backup_path)
        
        # Create backup filename with timestamp
        timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        backup_filename = f"{source_path.stem}_{timestamp}{source_path.suffix}"
        backup_file = backup_path / backup_filename
        
        return self.copy_file(source_path, backup_file)
    
    def merge_text_files(self, file_paths: List[Union[str, Path]], 
                        output_path: Union[str, Path],
                        separator: str = "\n\n") -> Path:
        """Merge multiple text files into one"""
        merged_content = []
        
        for file_path in file_paths:
            try:
                content = self.read_text_file(file_path)
                merged_content.append(f"--- {Path(file_path).name} ---")
                merged_content.append(content)
                merged_content.append(separator)
            except Exception as e:
                logger.warning(f"Error reading {file_path}: {e}")
        
        return self.write_text_file(output_path, "\n".join(merged_content))
    
    def watch_directory(self, directory: Union[str, Path], 
                       callback, 
                       pattern: str = "*"):
        """Watch directory for changes (simple polling implementation)"""
        from time import sleep
        
        directory_path = Path(directory)
        if not directory_path.exists():
            raise FileNotFoundError(f"Directory not found: {directory}")
        
        known_files = set(self.list_files(directory_path, pattern))
        
        while True:
            try:
                current_files = set(self.list_files(directory_path, pattern))
                
                # Check for new files
                new_files = current_files - known_files
                for file_path in new_files:
                    callback(file_path, "created")
                
                # Check for deleted files
                deleted_files = known_files - current_files
                for file_path in deleted_files:
                    callback(file_path, "deleted")
                
                known_files = current_files
                sleep(2)  # Poll every 2 seconds
                
            except KeyboardInterrupt:
                logger.info("Directory watching stopped")
                break
            except Exception as e:
                logger.error(f"Error watching directory: {e}")
                sleep(5)