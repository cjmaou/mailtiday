# Check what methods exist in PatternCache
head -n 20 "$0"








cd ~/myrepo/gmail_agent
cat > ui/ui_server.py << 'EOF'
"""
UI Server - FastAPI backend for the learning UI.
All configuration comes from .env via settings.py
"""

import logging
import secrets
import json
from pathlib import Path
from datetime import datetime
from typing import Optional, Dict, Any, List
from fastapi import FastAPI, HTTPException, Depends, Header
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles
from fastapi.responses import FileResponse
from pydantic import BaseModel
import uvicorn

logger = logging.getLogger(__name__)

# ─── Models ──────────────────────────────────────────────────────────────────

class RuleCreate(BaseModel):
    sender: str
    subject_pattern: Optional[str] = None
    body_keywords: Optional[List[str]] = None
    category: str
    action: str
    confidence: float = 1.0
    description: Optional[str] = None
    notes: Optional[str] = None
    match_scope: Optional[str] = "exact_sender"


class RuleUpdate(BaseModel):
    notes: Optional[str] = None
    category: Optional[str] = None
    action: Optional[str] = None
    subject_pattern: Optional[str] = None
    body_keywords: Optional[List[str]] = None
    confidence: Optional[float] = None


class CacheClearRequest(BaseModel):
    cache_name: str


class CacheImportRequest(BaseModel):
    cache_name: str
    data: Dict[str, Any]


# ─── UI Server ─────────────────────────────────────────────────────────────

class UIServer:
    """FastAPI server for the learning UI."""
    
    def __init__(self, settings=None):
        if settings is None:
            from gmail.settings import get_settings
            self.settings = get_settings()
        else:
            self.settings = settings
        
        self.host = getattr(self.settings, 'ui_host', '127.0.0.1')
        self.port = int(getattr(self.settings, 'ui_port', 8765))
        self.auto_open = getattr(self.settings, 'ui_auto_open', True)
        
        self.auth_token = self._load_or_create_token()
        self.app = FastAPI(title="Gmail Agent UI", version="1.0.0")
        self._setup_routes()
        self._setup_static_files()
        
        self.app.add_middleware(
            CORSMiddleware,
            allow_origins=[f"http://{self.host}:{self.port}", "http://localhost:8765", "http://127.0.0.1:8765"],
            allow_credentials=True,
            allow_methods=["*"],
            allow_headers=["*"],
        )
        
        logger.info(f"UI Server initialized on {self.host}:{self.port}")
    
    def _load_or_create_token(self) -> str:
        if hasattr(self.settings, 'data_dir'):
            token_dir = self.settings.data_dir / "cache"
        else:
            token_dir = self.settings.base_dir / "data" / "cache"
        
        token_dir.mkdir(parents=True, exist_ok=True)
        token_file = token_dir / "ui_token.txt"
        
        if token_file.exists():
            try:
                return token_file.read_text().strip()
            except Exception as e:
                logger.warning(f"Failed to read token file: {e}")
        
        token = secrets.token_urlsafe(32)
        token_file.write_text(token)
        return token
    
    def _verify_token(self, x_token: Optional[str] = Header(None)) -> bool:
        if x_token is None:
            return False
        return secrets.compare_digest(x_token, self.auth_token)
    
    def _setup_static_files(self):
        static_dir = Path(__file__).parent / "static"
        static_dir.mkdir(parents=True, exist_ok=True)
        index_file = static_dir / "index.html"
        
        if not index_file.exists():
            index_file.write_text(self._get_default_html())
            logger.info(f"Created default UI at {index_file}")
        
        self.app.mount("/static", StaticFiles(directory=str(static_dir)), name="static")
        
        @self.app.get("/")
        async def serve_index():
            return FileResponse(str(index_file))
        
        @self.app.get("/index.html")
        async def serve_index_html():
            return FileResponse(str(index_file))
    
    def _get_default_html(self) -> str:
        return """<!DOCTYPE html>
<html><head><title>Gmail Agent UI</title></head><body><h1>Gmail Agent UI</h1></body></html>"""
    
    def _setup_routes(self):
        app = self.app
        
        @app.get("/api/health")
        async def health():
            return {"status": "ok", "token_required": True}
        
        @app.get("/api/auth/token")
        async def get_token():
            return {"token": self.auth_token}
        
        @app.get("/api/caches")
        async def list_caches(token: bool = Depends(self._verify_token)):
            if not token:
                raise HTTPException(status_code=401, detail="Invalid token")
            from gmail.cache_manager import get_cache_manager
            manager = get_cache_manager(self.settings)
            return manager.get_summary()
        
        @app.get("/api/caches/{name}/stats")
        async def cache_stats(name: str, token: bool = Depends(self._verify_token)):
            if not token:
                raise HTTPException(status_code=401, detail="Invalid token")
            from gmail.cache_manager import get_cache_manager
            manager = get_cache_manager(self.settings)
            stats = manager.get_stats(name)
            if stats is None:
                raise HTTPException(status_code=404, detail=f"Cache '{name}' not found")
            return stats
        
        @app.post("/api/caches/clear")
        async def clear_cache(request: CacheClearRequest, token: bool = Depends(self._verify_token)):
            if not token:
                raise HTTPException(status_code=401, detail="Invalid token")
            from gmail.cache_manager import get_cache_manager
            manager = get_cache_manager(self.settings)
            if request.cache_name == "all":
                return {"success": True, "results": manager.clear_all()}
            else:
                return {"success": manager.clear_cache(request.cache_name)}
        
        @app.post("/api/caches/export")
        async def export_cache(request: CacheClearRequest, token: bool = Depends(self._verify_token)):
            if not token:
                raise HTTPException(status_code=401, detail="Invalid token")
            from gmail.cache_manager import get_cache_manager
            manager = get_cache_manager(self.settings)
            data = manager.export_cache(request.cache_name)
            if data is None:
                raise HTTPException(status_code=404, detail=f"Cache '{request.cache_name}' not found")
            return data
        
        @app.post("/api/caches/import")
        async def import_cache(request: CacheImportRequest, token: bool = Depends(self._verify_token)):
            if not token:
                raise HTTPException(status_code=401, detail="Invalid token")
            from gmail.cache_manager import get_cache_manager
            manager = get_cache_manager(self.settings)
            return {"success": manager.import_cache(request.cache_name, request.data)}
        
        # ─── User Rules ────────────────────────────────────────────────────
        @app.get("/api/rules")
        async def list_rules(token: bool = Depends(self._verify_token)):
            if not token:
                raise HTTPException(status_code=401, detail="Invalid token")
            
            try:
                from learning.user_rule_store import get_user_rule_store
                store = get_user_rule_store()
                rules = store.list_rules()
                return {"rules": rules}
            except Exception as e:
                logger.error(f"Error listing rules: {e}")
                return {"rules": [], "error": str(e)}
        
        @app.post("/api/rules")
        async def create_rule(rule: RuleCreate, token: bool = Depends(self._verify_token)):
            if not token:
                raise HTTPException(status_code=401, detail="Invalid token")
            
            try:
                from learning.user_rule_store import get_user_rule_store
                store = get_user_rule_store()
                
                rule_id = store.add_rule(
                    sender_pattern=rule.sender,
                    category=rule.category,
                    action=rule.action,
                    match_scope=rule.match_scope or "exact_sender",
                    subject_pattern=rule.subject_pattern,
                    keywords=rule.body_keywords or [],
                    source_email_hash=None,
                    notes=rule.notes or rule.description or ""
                )
                
                return {"success": True, "rule": rule_id}
            except Exception as e:
                logger.error(f"Error creating rule: {e}")
                raise HTTPException(status_code=400, detail=str(e))
        
        @app.put("/api/rules/{rule_id}")
        async def update_rule(rule_id: str, rule: RuleUpdate, token: bool = Depends(self._verify_token)):
            if not token:
                raise HTTPException(status_code=401, detail="Invalid token")
            
            try:
                from learning.user_rule_store import get_user_rule_store
                store = get_user_rule_store()
                
                rules = store.list_rules()
                found = False
                
                for i, existing_rule in enumerate(rules):
                    if existing_rule.get('rule_id') == rule_id:
                        if rule.notes is not None:
                            rules[i]['notes'] = rule.notes
                        if rule.category is not None:
                            rules[i]['category'] = rule.category
                        if rule.action is not None:
                            rules[i]['action'] = rule.action
                        if rule.subject_pattern is not None:
                            rules[i]['subject_pattern'] = rule.subject_pattern
                        if rule.body_keywords is not None:
                            rules[i]['keywords'] = rule.body_keywords
                        if rule.confidence is not None:
                            rules[i]['confidence'] = rule.confidence
                        
                        rules[i]['last_updated'] = datetime.now().isoformat()
                        found = True
                        break
                
                if not found:
                    raise HTTPException(status_code=404, detail=f"Rule {rule_id} not found")
                
                store._rules = rules
                store._save()
                
                return {"success": True, "rule_id": rule_id}
            except Exception as e:
                logger.error(f"Error updating rule: {e}")
                raise HTTPException(status_code=400, detail=str(e))
        
        @app.delete("/api/rules/{rule_id}")
        async def delete_rule(rule_id: str, token: bool = Depends(self._verify_token)):
            if not token:
                raise HTTPException(status_code=401, detail="Invalid token")
            
            try:
                from learning.user_rule_store import get_user_rule_store
                store = get_user_rule_store()
                success = store.delete_rule(rule_id)
                return {"success": success}
            except Exception as e:
                raise HTTPException(status_code=400, detail=str(e))
        
        # ─── Categories ────────────────────────────────────────────────────
        @app.get("/api/categories")
        async def list_categories(token: bool = Depends(self._verify_token)):
            if not token:
                raise HTTPException(status_code=401, detail="Invalid token")
            
            try:
                from gmail.category_config import get_category_config
                config = get_category_config()
                
                categories = []
                actions = []
                purchase_categories = []
                
                if hasattr(config, 'get_categories'):
                    categories = config.get_categories()
                elif hasattr(config, 'categories'):
                    categories = list(config.categories.keys()) if isinstance(config.categories, dict) else config.categories
                elif hasattr(config, 'get_all_categories'):
                    categories = config.get_all_categories()
                elif hasattr(config, 'get_category_names'):
                    categories = config.get_category_names()
                
                if hasattr(config, 'get_actions'):
                    actions = config.get_actions()
                elif hasattr(config, 'actions'):
                    actions = list(config.actions.keys()) if isinstance(config.actions, dict) else config.actions
                elif hasattr(config, 'get_available_actions'):
                    actions = config.get_available_actions()
                
                if hasattr(config, 'get_purchase_categories'):
                    purchase_categories = config.get_purchase_categories()
                elif hasattr(config, 'purchase_categories'):
                    purchase_categories = config.purchase_categories
                
                if not categories:
                    categories = ['FINANCE_TRANSACTION', 'MARKETING', 'OTHER']
                if not actions:
                    actions = ['GENERATE', 'READ', 'KEEP']
                
                return {
                    "categories": categories,
                    "actions": actions,
                    "purchase_categories": purchase_categories
                }
            except Exception as e:
                logger.error(f"Error loading categories: {e}")
                return {
                    "categories": ['FINANCE_TRANSACTION', 'MARKETING', 'OTHER'],
                    "actions": ['GENERATE', 'READ', 'KEEP'],
                    "purchase_categories": ['FINANCE_TRANSACTION']
                }
        
        # ─── Backup & Restore ─────────────────────────────────────────────
        @app.get("/api/backup/list")
        async def list_backups(token: bool = Depends(self._verify_token)):
            if not token:
                raise HTTPException(status_code=401, detail="Invalid token")
            
            try:
                backup_dir = self.settings.data_dir / "backups"
                backup_dir.mkdir(parents=True, exist_ok=True)
                
                backups = []
                for f in sorted(backup_dir.glob("*.json"), key=lambda x: x.stat().st_mtime, reverse=True):
                    stat = f.stat()
                    backups.append({
                        "name": f.name,
                        "date": datetime.fromtimestamp(stat.st_mtime).strftime("%Y-%m-%d %H:%M:%S"),
                        "size": f"{stat.st_size / 1024:.1f} KB"
                    })
                return {"backups": backups}
            except Exception as e:
                return {"error": str(e), "backups": []}
        
        @app.post("/api/backup/create")
        async def create_backup(token: bool = Depends(self._verify_token)):
            if not token:
                raise HTTPException(status_code=401, detail="Invalid token")
            
            try:
                from gmail.cache_manager import get_cache_manager
                from learning.user_rule_store import get_user_rule_store
                import json
                from datetime import datetime
                
                manager = get_cache_manager(self.settings)
                
                data = {
                    "backup_date": datetime.now().isoformat(),
                    "version": "1.0",
                    "caches": {}
                }
                
                for cache_name in manager.list_caches():
                    export_data = manager.export_cache(cache_name)
                    if export_data is not None:
                        data["caches"][cache_name] = export_data
                
                try:
                    store = get_user_rule_store()
                    data["user_rules"] = store.list_rules()
                except:
                    pass
                
                backup_dir = self.settings.data_dir / "backups"
                backup_dir.mkdir(parents=True, exist_ok=True)
                
                timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
                filename = f"backup_{timestamp}.json"
                filepath = backup_dir / filename
                
                with open(filepath, 'w') as f:
                    json.dump(data, f, indent=2, default=str)
                
                return {"success": True, "filename": filename}
            except Exception as e:
                logger.error(f"Backup creation failed: {e}")
                raise HTTPException(status_code=500, detail=str(e))
        
        @app.post("/api/backup/restore/{filename}")
        async def restore_backup(filename: str, token: bool = Depends(self._verify_token)):
            if not token:
                raise HTTPException(status_code=401, detail="Invalid token")
            
            try:
                from gmail.cache_manager import get_cache_manager
                from learning.user_rule_store import get_user_rule_store
                import json
                
                backup_dir = self.settings.data_dir / "backups"
                filepath = backup_dir / filename
                
                if not filepath.exists():
                    raise HTTPException(status_code=404, detail=f"Backup {filename} not found")
                
                with open(filepath) as f:
                    data = json.load(f)
                
                manager = get_cache_manager(self.settings)
                
                for cache_name in manager.list_caches():
                    try:
                        manager.clear_cache(cache_name)
                    except:
                        pass
                
                try:
                    store = get_user_rule_store()
                    store.clear()
                except:
                    pass
                
                for cache_name, cache_data in data.get("caches", {}).items():
                    if cache_name in manager.list_caches():
                        try:
                            manager.import_cache(cache_name, cache_data)
                        except Exception as e:
                            logger.warning(f"Failed to restore cache {cache_name}: {e}")
                
                if "user_rules" in data:
                    try:
                        store = get_user_rule_store()
                        for rule_data in data["user_rules"]:
                            try:
                                store.add_rule(
                                    sender_pattern=rule_data.get('sender_pattern', rule_data.get('sender', '')),
                                    category=rule_data.get('category', 'OTHER'),
                                    action=rule_data.get('action', 'KEEP'),
                                    match_scope=rule_data.get('match_scope', 'exact_sender'),
                                    subject_pattern=rule_data.get('subject_pattern', None),
                                    keywords=rule_data.get('keywords', rule_data.get('body_keywords', [])),
                                    source_email_hash=rule_data.get('source_email_hash', None),
                                    notes=rule_data.get('notes', '')
                                )
                            except Exception as e:
                                logger.warning(f"Failed to restore rule: {e}")
                    except Exception as e:
                        logger.warning(f"Failed to restore rules: {e}")
                
                return {"success": True}
            except Exception as e:
                logger.error(f"Restore failed: {e}")
                raise HTTPException(status_code=500, detail=str(e))
        
        @app.post("/api/backup/restore")
        async def restore_backup_file(data: Dict[str, Any], token: bool = Depends(self._verify_token)):
            if not token:
                raise HTTPException(status_code=401, detail="Invalid token")
            
            try:
                from gmail.cache_manager import get_cache_manager
                from learning.user_rule_store import get_user_rule_store
                import json
                
                manager = get_cache_manager(self.settings)
                
                for cache_name in manager.list_caches():
                    try:
                        manager.clear_cache(cache_name)
                    except:
                        pass
                
                try:
                    store = get_user_rule_store()
                    store.clear()
                except:
                    pass
                
                for cache_name, cache_data in data.get("caches", {}).items():
                    if cache_name in manager.list_caches():
                        try:
                            manager.import_cache(cache_name, cache_data)
                        except Exception as e:
                            logger.warning(f"Failed to restore cache {cache_name}: {e}")
                
                if "user_rules" in data:
                    try:
                        store = get_user_rule_store()
                        for rule_data in data["user_rules"]:
                            try:
                                store.add_rule(
                                    sender_pattern=rule_data.get('sender_pattern', rule_data.get('sender', '')),
                                    category=rule_data.get('category', 'OTHER'),
                                    action=rule_data.get('action', 'KEEP'),
                                    match_scope=rule_data.get('match_scope', 'exact_sender'),
                                    subject_pattern=rule_data.get('subject_pattern', None),
                                    keywords=rule_data.get('keywords', rule_data.get('body_keywords', [])),
                                    source_email_hash=rule_data.get('source_email_hash', None),
                                    notes=rule_data.get('notes', '')
                                )
                            except Exception as e:
                                logger.warning(f"Failed to restore rule: {e}")
                    except Exception as e:
                        logger.warning(f"Failed to restore rules: {e}")
                
                return {"success": True}
            except Exception as e:
                logger.error(f"Restore failed: {e}")
                raise HTTPException(status_code=500, detail=str(e))
        
        @app.delete("/api/backup/delete/{filename}")
        async def delete_backup(filename: str, token: bool = Depends(self._verify_token)):
            if not token:
                raise HTTPException(status_code=401, detail="Invalid token")
            
            try:
                backup_dir = self.settings.data_dir / "backups"
                filepath = backup_dir / filename
                
                if not filepath.exists():
                    raise HTTPException(status_code=404, detail=f"Backup {filename} not found")
                
                filepath.unlink()
                return {"success": True}
            except Exception as e:
                logger.error(f"Delete backup failed: {e}")
                raise HTTPException(status_code=500, detail=str(e))
        
        @app.get("/api/status")
        async def status(token: bool = Depends(self._verify_token)):
            if not token:
                raise HTTPException(status_code=401, detail="Invalid token")
            from gmail.cache_manager import get_cache_manager
            manager = get_cache_manager(self.settings)
            return {
                "settings": {
                    "base_dir": str(self.settings.base_dir),
                    "data_dir": str(self.settings.data_dir) if hasattr(self.settings, 'data_dir') else str(self.settings.base_dir),
                    "llm_backend": getattr(self.settings, 'llm_backend', 'ollama'),
                    "llm_model": getattr(self.settings, 'llm_model', 'unknown'),
                },
                "caches": manager.get_summary()
            }
    
    def run(self):
        if self.auto_open:
            try:
                import webbrowser
                webbrowser.open(f"http://{self.host}:{self.port}")
            except:
                print(f"Please open http://{self.host}:{self.port} in your browser")
        
        uvicorn.run(
            self.app,
            host=self.host,
            port=self.port,
            log_level="info",
            access_log=False
        )


_ui_server: Optional[UIServer] = None

def get_ui_server(settings=None) -> UIServer:
    global _ui_server
    if _ui_server is None:
        _ui_server = UIServer(settings)
    return _ui_server
EOF

echo "✅ Fixed UI Server"