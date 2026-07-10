# Check what methods exist in PatternCache
head -n 20 "$0"







cd ~/myrepo/gmail_agent
cat > ui/static/index.html << 'EOF'
<!DOCTYPE html>
<html>
<head>
    <title>Gmail Agent - Learning UI</title>
    <meta charset="UTF-8">
    <meta http-equiv="Cache-Control" content="no-cache, no-store, must-revalidate">
    <meta http-equiv="Pragma" content="no-cache">
    <meta http-equiv="Expires" content="0">
    <style>
        * { margin: 0; padding: 0; box-sizing: border-box; }
        body { font-family: -apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, sans-serif; background: #f5f7fa; color: #1a202c; padding: 20px; }
        .container { max-width: 1200px; margin: 0 auto; }
        header { background: linear-gradient(135deg, #667eea 0%, #764ba2 100%); color: white; padding: 20px 30px; border-radius: 12px; margin-bottom: 30px; }
        header h1 { font-size: 24px; font-weight: 600; }
        header p { opacity: 0.8; margin-top: 5px; }
        .grid { display: grid; grid-template-columns: repeat(auto-fit, minmax(200px, 1fr)); gap: 20px; margin-bottom: 30px; }
        .card { background: white; border-radius: 12px; padding: 20px; box-shadow: 0 2px 4px rgba(0,0,0,0.1); }
        .card h2 { font-size: 14px; font-weight: 600; margin-bottom: 10px; color: #4a5568; }
        .card .value { font-size: 32px; font-weight: 700; color: #2d3748; }
        .card .sub { font-size: 12px; color: #718096; margin-top: 5px; }
        .tab-bar { display: flex; gap: 10px; margin-bottom: 20px; border-bottom: 2px solid #e2e8f0; flex-wrap: wrap; }
        .tab { padding: 10px 20px; cursor: pointer; border-bottom: 2px solid transparent; }
        .tab.active { border-bottom-color: #667eea; color: #667eea; font-weight: 600; }
        .tab-content { display: none; padding: 20px 0; }
        .tab-content.active { display: block; }
        .loading-text { text-align: center; padding: 40px; color: #718096; }
        .error-text { color: #fc8181; padding: 20px; background: #fff5f5; border-radius: 8px; }
        pre { background: #f7fafc; padding: 15px; border-radius: 6px; font-size: 13px; overflow: auto; max-height: 400px; }
        .rule-item { padding: 10px 0; border-bottom: 1px solid #e2e8f0; display: flex; justify-content: space-between; align-items: flex-start; }
        .rule-item:last-child { border-bottom: none; }
        .rule-item .info { flex: 1; margin-right: 15px; }
        .rule-item .info .rule-id { font-size: 11px; color: #a0aec0; font-family: monospace; }
        .rule-item .info .sender { font-weight: 600; font-size: 14px; }
        .rule-item .info .details { font-size: 13px; color: #718096; margin-top: 2px; }
        .rule-item .info .notes { font-size: 12px; color: #ed8936; margin-top: 3px; }
        .rule-item .info .no-notes { font-size: 12px; color: #a0aec0; margin-top: 3px; font-style: italic; }
        .rule-item .info .meta { font-size: 11px; color: #a0aec0; margin-top: 3px; }
        .rule-item .info .meta span { margin-right: 12px; }
        .rule-item .actions { display: flex; align-items: flex-start; gap: 5px; flex-wrap: wrap; }
        .rule-item .actions button { padding: 4px 12px; border: none; border-radius: 4px; cursor: pointer; font-size: 12px; }
        .rule-item .actions .edit { background: #bee3f8; color: #2b6cb0; }
        .rule-item .actions .edit:hover { background: #90cdf4; }
        .rule-item .actions .delete { background: #fed7d7; color: #9b2c2c; }
        .rule-item .actions .delete:hover { background: #feb2b2; }
        .form-group { margin-bottom: 15px; }
        .form-group label { display: block; font-size: 14px; font-weight: 500; margin-bottom: 5px; color: #4a5568; }
        .form-group input, .form-group select, .form-group textarea { 
            width: 100%; padding: 8px 12px; border: 1px solid #e2e8f0; border-radius: 6px; font-size: 14px; 
            font-family: -apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, sans-serif;
        }
        .form-group textarea { min-height: 80px; font-family: monospace; }
        .form-row { display: grid; grid-template-columns: 1fr 1fr; gap: 15px; }
        .btn { padding: 8px 20px; border: none; border-radius: 6px; font-weight: 500; cursor: pointer; }
        .btn-primary { background: #667eea; color: white; }
        .btn-primary:hover { background: #5a67d8; }
        .btn-danger { background: #fc8181; color: white; }
        .btn-danger:hover { background: #f56565; }
        .btn-success { background: #48bb78; color: white; }
        .btn-success:hover { background: #38a169; }
        .btn-warning { background: #ed8936; color: white; }
        .btn-warning:hover { background: #dd6b20; }
        .toast { position: fixed; bottom: 20px; right: 20px; padding: 12px 24px; border-radius: 8px; color: white; font-weight: 500; z-index: 1000; display: none; }
        .toast.success { background: #48bb78; }
        .toast.error { background: #fc8181; }
        .toast.info { background: #667eea; }
        .toast.warning { background: #ed8936; }
        .debug { background: #fefcbf; padding: 10px; border-radius: 6px; font-size: 12px; color: #744210; margin-top: 10px; }
        .helper-text { font-size: 12px; color: #718096; margin-top: 4px; }
        .cached-badge { font-size: 11px; background: #e2e8f0; color: #4a5568; padding: 2px 8px; border-radius: 10px; margin-left: 8px; }
        .pattern-display { background: #f7fafc; padding: 12px; border-radius: 6px; font-family: monospace; font-size: 13px; margin-top: 5px; border-left: 3px solid #667eea; }
        .pattern-display .label { color: #718096; font-size: 12px; font-family: -apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, sans-serif; }
        .from-config { font-size: 11px; color: #48bb78; margin-left: 8px; }
        .from-fallback { font-size: 11px; color: #ed8936; margin-left: 8px; }
        .action-bar { display: flex; gap: 10px; flex-wrap: wrap; margin-top: 15px; }
        .backup-item { padding: 10px; background: #f7fafc; border-radius: 6px; margin-bottom: 10px; display: flex; justify-content: space-between; align-items: center; }
        .backup-item .info { font-size: 13px; }
        .backup-item .info .name { font-weight: 600; }
        .backup-item .info .date { color: #718096; }
        .backup-item .actions button { margin-left: 5px; padding: 4px 12px; border: none; border-radius: 4px; cursor: pointer; }
        .backup-item .actions .restore { background: #bee3f8; color: #2b6cb0; }
        .backup-item .actions .restore:hover { background: #90cdf4; }
        .backup-item .actions .delete-backup { background: #fed7d7; color: #9b2c2c; }
        .backup-item .actions .delete-backup:hover { background: #feb2b2; }
        .modal { display: none; position: fixed; top: 0; left: 0; width: 100%; height: 100%; background: rgba(0,0,0,0.5); z-index: 1000; align-items: center; justify-content: center; }
        .modal.active { display: flex; }
        .modal-content { background: white; border-radius: 12px; padding: 30px; max-width: 500px; width: 90%; max-height: 80vh; overflow-y: auto; }
        .modal-content h2 { margin-bottom: 15px; }
        .modal-content .btn-group { display: flex; gap: 10px; margin-top: 20px; justify-content: flex-end; }
        .badge { display: inline-block; padding: 1px 8px; border-radius: 12px; font-size: 10px; font-weight: 600; }
        .badge-finance { background: #c6f6d5; color: #276749; }
        .badge-marketing { background: #bee3f8; color: #2b6cb0; }
        .badge-other { background: #e2e8f0; color: #4a5568; }
        .badge-personal { background: #fefcbf; color: #744210; }
        .badge-social { background: #fed7d7; color: #9b2c2c; }
        .badge-work { background: #e9d8fd; color: #553c9a; }
        .edit-notes-textarea { width: 100%; min-height: 100px; padding: 10px; border: 1px solid #e2e8f0; border-radius: 6px; font-family: inherit; font-size: 14px; resize: vertical; }
    </style>
</head>
<body>
    <div class="container">
        <header>
            <h1>🧠 Gmail Agent - Learning UI</h1>
            <p>Manage user rules, caches, and classification settings</p>
        </header>

        <div class="grid" id="stats">
            <div class="card">
                <h2>📊 Caches</h2>
                <div class="value" id="cache-count"><span class="loading">...</span></div>
                <div class="sub">Total registered</div>
            </div>
            <div class="card">
                <h2>📝 Rules</h2>
                <div class="value" id="rule-count"><span class="loading">...</span></div>
                <div class="sub">User-defined</div>
            </div>
            <div class="card">
                <h2>🧩 Patterns</h2>
                <div class="value" id="pattern-count"><span class="loading">...</span></div>
                <div class="sub">Learned patterns</div>
            </div>
            <div class="card">
                <h2>📬 Senders</h2>
                <div class="value" id="sender-count"><span class="loading">...</span></div>
                <div class="sub">Known senders</div>
            </div>
        </div>

        <div class="tab-bar">
            <div class="tab active" data-tab="rules">📝 Rules</div>
            <div class="tab" data-tab="create">➕ Create Rule</div>
            <div class="tab" data-tab="patterns">🧩 Patterns</div>
            <div class="tab" data-tab="caches">💾 Caches</div>
            <div class="tab" data-tab="backup">💿 Backup & Restore</div>
            <div class="tab" data-tab="status">📊 Status</div>
            <div class="tab" data-tab="debug">🔍 Debug</div>
        </div>

        <div class="tab-content active" id="tab-rules">
            <div class="card">
                <h2>User Rules</h2>
                <p style="color: #718096; margin-bottom: 15px; font-size: 14px;">
                    Rules override LLM classification. Click ✏️ Edit Notes to update a rule's notes.
                </p>
                <div id="rules-list"><div class="loading-text">Loading...</div></div>
            </div>
        </div>

        <div class="tab-content" id="tab-create">
            <div class="card">
                <h2>Create Classification Rule</h2>
                <p style="color: #718096; margin-bottom: 15px; font-size: 14px;">
                    Rules automatically classify emails. Form data is saved if creation fails.
                </p>
                
                <div class="form-group">
                    <label>Sender (email or domain) *</label>
                    <input type="text" id="rule-sender" placeholder="amazon.com or noreply@bank.com">
                    <div class="helper-text">Use domain (amazon.com) or full email (noreply@amazon.com)</div>
                </div>
                
                <div class="form-group">
                    <label>Subject Pattern (optional - regex supported)</label>
                    <input type="text" id="rule-subject" placeholder=".*order.*|.*purchase.*">
                    <div class="helper-text">Use .* for wildcard. Example: .*order.* matches any subject with "order"</div>
                </div>
                
                <div class="form-group">
                    <label>Body Keywords (comma separated - optional)</label>
                    <input type="text" id="rule-keywords" placeholder="purchase, order, receipt, total">
                    <div class="helper-text">Email must contain at least one of these keywords</div>
                </div>
                
                <div class="form-row">
                    <div class="form-group">
                        <label>Category * <span id="category-source" class="from-fallback">(loading...)</span></label>
                        <select id="rule-category">
                            <option value="">Loading categories...</option>
                        </select>
                        <div class="helper-text">Categories from encrypted config</div>
                    </div>
                    <div class="form-group">
                        <label>Action * <span id="action-source" class="from-fallback">(loading...)</span></label>
                        <select id="rule-action">
                            <option value="">Loading actions...</option>
                        </select>
                        <div class="helper-text">Actions from encrypted config</div>
                    </div>
                </div>
                
                <div class="form-group">
                    <label>Confidence (0.0 - 1.0)</label>
                    <input type="number" id="rule-confidence" value="1.0" step="0.1" min="0" max="1">
                    <div class="helper-text">1.0 = always apply, 0.7 = apply if confidence > 70%</div>
                </div>
                
                <div class="form-group">
                    <label>Notes (optional)</label>
                    <input type="text" id="rule-notes" placeholder="Amazon purchase orders - auto-generate receipts">
                    <span id="cached-indicator"></span>
                    <div class="helper-text">This will be stored in the 'notes' field and displayed in the rules list</div>
                </div>
                
                <button class="btn btn-primary" onclick="createRule()">Create Rule</button>
                <button class="btn btn-danger" onclick="clearCachedForm()" style="margin-left: 10px;">Clear Cache</button>
                <span id="create-status" style="margin-left: 15px; font-size: 14px;"></span>
            </div>
            
            <div class="card" style="margin-top: 20px;">
                <h2>Quick Examples</h2>
                <div id="examples-content" style="font-size: 14px; color: #4a5568;">
                    <p>Loading examples...</p>
                </div>
            </div>
        </div>

        <div class="tab-content" id="tab-patterns">
            <div class="card">
                <h2>Learned Patterns</h2>
                <p style="color: #718096; margin-bottom: 15px; font-size: 14px;">
                    Patterns are automatically learned from LLM extractions. They help classify similar emails.
                </p>
                <div id="patterns-list"><div class="loading-text">Loading...</div></div>
            </div>
        </div>

        <div class="tab-content" id="tab-caches">
            <div class="card">
                <h2>Cache Management</h2>
                <p style="color: #718096; margin-bottom: 15px; font-size: 14px;">
                    Clear caches to reset learned data. Rules are preserved unless you choose to clear them.
                </p>
                <div id="cache-list"><div class="loading-text">Loading...</div></div>
                <div class="action-bar">
                    <button class="btn btn-warning" onclick="clearAllCachesKeepRules()">🗑️ Clear All Caches (Keep Rules)</button>
                    <button class="btn btn-danger" onclick="clearAllCaches()">⚠️ Clear All (Including Rules)</button>
                </div>
            </div>
        </div>

        <div class="tab-content" id="tab-backup">
            <div class="card">
                <h2>💿 Backup & Restore</h2>
                <p style="color: #718096; margin-bottom: 15px; font-size: 14px;">
                    Backup all caches and rules to a JSON file. Restore from a backup if system crashes.
                </p>
                <div class="action-bar">
                    <button class="btn btn-success" onclick="createBackup()">💾 Create Backup</button>
                    <button class="btn btn-primary" onclick="document.getElementById('restore-file-input').click()">📂 Restore from Backup</button>
                    <input type="file" id="restore-file-input" accept=".json" style="display:none" onchange="restoreBackup(event)">
                </div>
                <div id="backup-list" style="margin-top: 20px;">
                    <h3>Recent Backups</h3>
                    <div id="backup-files"><div class="loading-text">Loading backups...</div></div>
                </div>
            </div>
        </div>

        <div class="tab-content" id="tab-status">
            <div class="card">
                <h2>System Status</h2>
                <div id="status-content"><div class="loading-text">Loading...</div></div>
            </div>
        </div>

        <div class="tab-content" id="tab-debug">
            <div class="card">
                <h2>🔍 Debug</h2>
                <div id="debug-content"><div class="loading-text">Loading...</div></div>
            </div>
        </div>
    </div>

    <div class="toast" id="toast"></div>

    <!-- Edit Notes Modal -->
    <div class="modal" id="edit-modal">
        <div class="modal-content">
            <h2>✏️ Edit Notes</h2>
            <p style="color: #718096; margin-bottom: 15px; font-size: 14px;">
                Update the notes for rule: <strong id="edit-rule-id-display"></strong>
            </p>
            <div class="form-group">
                <label>Notes</label>
                <textarea class="edit-notes-textarea" id="edit-notes-text" placeholder="Enter notes for this rule..."></textarea>
            </div>
            <div class="btn-group">
                <button class="btn btn-primary" onclick="saveNotes()">💾 Save</button>
                <button class="btn btn-danger" onclick="closeEditModal()">Cancel</button>
            </div>
        </div>
    </div>

    <!-- Confirm Modal -->
    <div class="modal" id="confirm-modal">
        <div class="modal-content">
            <h2 id="modal-title">Confirm</h2>
            <p id="modal-message">Are you sure?</p>
            <div class="btn-group">
                <button class="btn btn-primary" onclick="confirmAction()">Yes</button>
                <button class="btn btn-danger" onclick="closeModal()">Cancel</button>
            </div>
        </div>
    </div>

    <script>
        const STORAGE_KEY = 'gmail_agent_rule_form';
        let cachedToken = null;
        let categoriesData = null;
        let usingFallback = true;
        let pendingAction = null;
        let pendingData = null;
        let isInitialized = false;
        let editRuleId = null;

        function showToast(message, type = 'info') {
            const toast = document.getElementById('toast');
            toast.textContent = message;
            toast.className = 'toast ' + type;
            toast.style.display = 'block';
            setTimeout(() => { toast.style.display = 'none'; }, 4000);
        }

        function openModal(title, message, action, data = null) {
            document.getElementById('modal-title').textContent = title;
            document.getElementById('modal-message').textContent = message;
            document.getElementById('confirm-modal').classList.add('active');
            pendingAction = action;
            pendingData = data;
        }

        function closeModal() {
            document.getElementById('confirm-modal').classList.remove('active');
            pendingAction = null;
            pendingData = null;
        }

        function confirmAction() {
            if (pendingAction) {
                pendingAction(pendingData);
            }
            closeModal();
        }

        // ─── Edit Notes Modal ──────────────────────────────────────────────
        function openEditModal(ruleId, currentNotes) {
            editRuleId = ruleId;
            document.getElementById('edit-rule-id-display').textContent = ruleId;
            document.getElementById('edit-notes-text').value = currentNotes || '';
            document.getElementById('edit-modal').classList.add('active');
        }

        function closeEditModal() {
            document.getElementById('edit-modal').classList.remove('active');
            editRuleId = null;
        }

        async function saveNotes() {
            const notes = document.getElementById('edit-notes-text').value.trim();
            if (!editRuleId) {
                showToast('No rule selected', 'error');
                return;
            }

            const result = await fetchAPI('rules/' + editRuleId, {
                method: 'PUT',
                body: JSON.stringify({ notes: notes })
            });

            if (result && !result.error) {
                showToast('✅ Notes updated successfully', 'success');
                closeEditModal();
                loadRules();
                loadStats();
            } else {
                showToast('❌ Failed to update notes: ' + (result?.error || 'Unknown'), 'error');
            }
        }

        function getCategoryBadge(category) {
            const map = {
                'FINANCE_TRANSACTION': 'badge-finance',
                'FINANCE_STATEMENT': 'badge-finance',
                'FINANCE_BILL_DUE': 'badge-finance',
                'MARKETING': 'badge-marketing',
                'PERSONAL': 'badge-personal',
                'SOCIAL_MEDIA': 'badge-social',
                'WORK_IMPORTANT': 'badge-work',
                'WORK_NOTIFICATION': 'badge-work',
                'OTHER': 'badge-other'
            };
            return map[category] || 'badge-other';
        }

        async function loadCategories() {
            try {
                const data = await fetchAPI('categories');
                if (data && !data.error) {
                    categoriesData = data;
                    
                    let categories = [];
                    let actions = data.actions || ['GENERATE', 'READ', 'KEEP'];
                    
                    if (data.categories) {
                        if (Array.isArray(data.categories)) {
                            categories = data.categories;
                        } else if (typeof data.categories === 'object') {
                            categories = Object.keys(data.categories);
                        }
                    }
                    
                    if (categories.length > 0) {
                        usingFallback = false;
                        
                        const categorySelect = document.getElementById('rule-category');
                        categorySelect.innerHTML = '';
                        categories.forEach(cat => {
                            const option = document.createElement('option');
                            option.value = cat;
                            option.textContent = cat;
                            categorySelect.appendChild(option);
                        });
                        document.getElementById('category-source').textContent = '(from config)';
                        document.getElementById('category-source').className = 'from-config';
                        
                        const actionSelect = document.getElementById('rule-action');
                        actionSelect.innerHTML = '';
                        actions.forEach(action => {
                            const option = document.createElement('option');
                            option.value = action;
                            option.textContent = action;
                            actionSelect.appendChild(option);
                        });
                        document.getElementById('action-source').textContent = '(from config)';
                        document.getElementById('action-source').className = 'from-config';
                        
                        updateExamples(categories, actions, data.purchase_categories || []);
                    } else {
                        setDefaultCategories();
                    }
                } else {
                    setDefaultCategories();
                }
            } catch (e) {
                setDefaultCategories();
            }
            
            loadFormFromCache();
        }

        function setDefaultCategories() {
            usingFallback = true;
            
            const categorySelect = document.getElementById('rule-category');
            categorySelect.innerHTML = '';
            ['FINANCE_TRANSACTION', 'MARKETING', 'OTHER'].forEach(cat => {
                const option = document.createElement('option');
                option.value = cat;
                option.textContent = cat;
                categorySelect.appendChild(option);
            });
            
            const actionSelect = document.getElementById('rule-action');
            actionSelect.innerHTML = '';
            ['GENERATE', 'READ', 'KEEP'].forEach(action => {
                const option = document.createElement('option');
                option.value = action;
                option.textContent = action;
                actionSelect.appendChild(option);
            });
            
            document.getElementById('category-source').textContent = '(using defaults)';
            document.getElementById('category-source').className = 'from-fallback';
            document.getElementById('action-source').textContent = '(using defaults)';
            document.getElementById('action-source').className = 'from-fallback';
            
            updateExamples(['FINANCE_TRANSACTION', 'MARKETING', 'OTHER'], ['GENERATE', 'READ', 'KEEP'], []);
        }

        function updateExamples(categories, actions, purchaseCategories) {
            const container = document.getElementById('examples-content');
            let html = '';
            if (purchaseCategories && purchaseCategories.length > 0) {
                html += `<p><strong>Purchase categories (auto-generate receipts):</strong> ${purchaseCategories.join(', ')}</p>`;
            }
            html += `<p><strong>All categories:</strong> ${categories.join(', ')}</p>`;
            html += `<p><strong>All actions:</strong> ${actions.join(', ')}</p>`;
            html += `<hr style="margin: 10px 0; border-color: #e2e8f0;">`;
            html += `<p><strong>Amazon orders:</strong> sender=amazon.com, subject=.*order.*, category=FINANCE_TRANSACTION, action=GENERATE</p>`;
            html += `<p><strong>Bank alerts:</strong> sender=@chase.com, category=FINANCE_TRANSACTION, action=GENERATE</p>`;
            html += `<p><strong>Newsletters:</strong> sender=newsletter.com, category=MARKETING, action=READ</p>`;
            html += `<p><strong>Work emails:</strong> sender=@company.com, category=OTHER, action=KEEP</p>`;
            container.innerHTML = html;
        }

        function saveFormToCache() {
            const data = {
                sender: document.getElementById('rule-sender').value,
                subject: document.getElementById('rule-subject').value,
                keywords: document.getElementById('rule-keywords').value,
                category: document.getElementById('rule-category').value,
                action: document.getElementById('rule-action').value,
                confidence: document.getElementById('rule-confidence').value,
                notes: document.getElementById('rule-notes').value,
                timestamp: Date.now()
            };
            localStorage.setItem(STORAGE_KEY, JSON.stringify(data));
            document.getElementById('cached-indicator').innerHTML = '<span class="cached-badge">💾 Cached</span>';
        }

        function loadFormFromCache() {
            const cached = localStorage.getItem(STORAGE_KEY);
            if (!cached) return false;
            
            try {
                const data = JSON.parse(cached);
                if (Date.now() - data.timestamp > 3600000) {
                    localStorage.removeItem(STORAGE_KEY);
                    return false;
                }
                
                document.getElementById('rule-sender').value = data.sender || '';
                document.getElementById('rule-subject').value = data.subject || '';
                document.getElementById('rule-keywords').value = data.keywords || '';
                
                if (data.category) {
                    const catSelect = document.getElementById('rule-category');
                    if ([...catSelect.options].some(opt => opt.value === data.category)) {
                        catSelect.value = data.category;
                    }
                }
                if (data.action) {
                    const actionSelect = document.getElementById('rule-action');
                    if ([...actionSelect.options].some(opt => opt.value === data.action)) {
                        actionSelect.value = data.action;
                    }
                }
                
                document.getElementById('rule-confidence').value = data.confidence || '1.0';
                document.getElementById('rule-notes').value = data.notes || '';
                document.getElementById('cached-indicator').innerHTML = '<span class="cached-badge">💾 Restored from cache</span>';
                return true;
            } catch (e) {
                localStorage.removeItem(STORAGE_KEY);
                return false;
            }
        }

        function clearCachedForm() {
            localStorage.removeItem(STORAGE_KEY);
            document.getElementById('cached-indicator').innerHTML = '';
            showToast('Form cache cleared', 'info');
        }

        document.querySelectorAll('#tab-create input, #tab-create select').forEach(el => {
            el.addEventListener('input', saveFormToCache);
            el.addEventListener('change', saveFormToCache);
        });

        async function getToken() {
            if (cachedToken) return cachedToken;
            try {
                const resp = await fetch('/api/auth/token');
                const data = await resp.json();
                cachedToken = data.token;
                return cachedToken;
            } catch (e) {
                return null;
            }
        }

        async function fetchAPI(endpoint, options = {}) {
            const token = await getToken();
            if (!token) return { error: 'No token' };
            
            const headers = { 'Content-Type': 'application/json', 'X-Token': token, ...options.headers };
            try {
                const resp = await fetch('/api/' + endpoint, { ...options, headers });
                if (!resp.ok) {
                    const text = await resp.text();
                    return { error: `HTTP ${resp.status}: ${text}` };
                }
                return await resp.json();
            } catch (e) {
                return { error: e.message };
            }
        }

        document.querySelectorAll('.tab').forEach(tab => {
            tab.addEventListener('click', function() {
                document.querySelectorAll('.tab').forEach(t => t.classList.remove('active'));
                document.querySelectorAll('.tab-content').forEach(c => c.classList.remove('active'));
                this.classList.add('active');
                const tabName = this.dataset.tab;
                document.getElementById('tab-' + tabName).classList.add('active');
                if (tabName === 'rules') loadRules();
                if (tabName === 'patterns') loadPatterns();
                if (tabName === 'caches') loadCaches();
                if (tabName === 'backup') loadBackups();
                if (tabName === 'status') loadStatus();
                if (tabName === 'debug') loadDebug();
                if (tabName === 'create') {
                    loadFormFromCache();
                }
            });
        });

        async function loadRules() {
            const container = document.getElementById('rules-list');
            container.innerHTML = '<div class="loading-text">Loading...</div>';
            const data = await fetchAPI('rules');
            if (data && !data.error && data.rules && data.rules.length > 0) {
                container.innerHTML = data.rules.map((rule, index) => {
                    const ruleId = rule.id || rule.rule_id || 'N/A';
                    const category = rule.category || 'OTHER';
                    const badgeClass = getCategoryBadge(category);
                    const notes = rule.notes || '';
                    const hasNotes = notes && notes.trim().length > 0;
                    
                    return `
                    <div class="rule-item">
                        <div class="info">
                            <div class="rule-id">🆔 ${ruleId}</div>
                            <div class="sender">#${index + 1}: ${rule.sender_pattern || rule.sender || 'Any'}</div>
                            <div class="details">
                                <span class="badge ${badgeClass}">${category}</span>
                                → ${rule.action || 'KEEP'}
                                ${rule.subject_pattern && rule.subject_pattern !== '.*' ? ` | Subject: ${rule.subject_pattern}` : ''}
                                ${rule.keywords && rule.keywords.length > 0 ? ` | Keywords: ${rule.keywords.join(', ')}` : ''}
                                ${rule.confidence && rule.confidence < 1 ? ` | Confidence: ${rule.confidence}` : ''}
                            </div>
                            ${hasNotes ? `<div class="notes">📝 ${notes}</div>` : `<div class="no-notes">📝 No notes</div>`}
                            <div class="meta">
                                <span>📅 Created: ${rule.created ? new Date(rule.created).toLocaleString() : 'N/A'}</span>
                                ${rule.uses !== undefined ? `<span>📊 Uses: ${rule.uses}</span>` : ''}
                                ${rule.last_used ? `<span>⏱️ Last used: ${new Date(rule.last_used).toLocaleString()}</span>` : ''}
                            </div>
                        </div>
                        <div class="actions">
                            <button class="edit" onclick="openEditModal('${ruleId}', '${(notes || '').replace(/'/g, "\\'")}')">✏️ Edit Notes</button>
                            <button class="delete" onclick="deleteRule('${ruleId}')">🗑️ Delete</button>
                        </div>
                    </div>
                `}).join('');
            } else {
                container.innerHTML = '<p style="color: #718096;">No rules defined yet. Create one in the "Create Rule" tab.</p>';
            }
        }

        async function loadPatterns() {
            const container = document.getElementById('patterns-list');
            container.innerHTML = '<div class="loading-text">Loading...</div>';
            const data = await fetchAPI('caches/patterns/stats');
            if (data && !data.error) {
                const patternsData = await fetchAPI('caches/patterns/export');
                if (patternsData && !patternsData.error) {
                    const patterns = patternsData.patterns || patternsData;
                    const entries = Object.entries(patterns);
                    if (entries.length > 0) {
                        container.innerHTML = entries.map(([key, value]) => `
                            <div class="rule-item">
                                <div class="info">
                                    <div class="sender">${key}</div>
                                    <div class="details">
                                        ${value.amount_pattern ? `<div class="pattern-display"><span class="label">Amount Pattern:</span> ${value.amount_pattern}</div>` : ''}
                                        ${value.vendor_pattern ? `<div class="pattern-display"><span class="label">Vendor Pattern:</span> ${value.vendor_pattern}</div>` : ''}
                                        ${value.subject_pattern ? `<div class="pattern-display"><span class="label">Subject Pattern:</span> ${value.subject_pattern}</div>` : ''}
                                        ${value.sender ? `<div class="pattern-display"><span class="label">Sender:</span> ${value.sender}</div>` : ''}
                                    </div>
                                </div>
                            </div>
                        `).join('');
                    } else {
                        container.innerHTML = '<p style="color: #718096;">No patterns learned yet. Process some emails to build patterns.</p>';
                    }
                } else {
                    container.innerHTML = '<p style="color: #718096;">No patterns found. Process some emails to build patterns.</p>';
                }
            } else {
                container.innerHTML = `<div class="error-text">Failed to load patterns: ${data?.error || 'Unknown error'}</div>`;
            }
        }

        async function loadCaches() {
            const container = document.getElementById('cache-list');
            container.innerHTML = '<div class="loading-text">Loading...</div>';
            const data = await fetchAPI('caches');
            container.innerHTML = data && !data.error ? '<pre>' + JSON.stringify(data, null, 2) + '</pre>' : 'Failed to load';
        }

        async function loadBackups() {
            const container = document.getElementById('backup-files');
            try {
                const data = await fetchAPI('backup/list');
                if (data && !data.error && data.backups && data.backups.length > 0) {
                    container.innerHTML = data.backups.map(b => `
                        <div class="backup-item">
                            <div class="info">
                                <div class="name">${b.name}</div>
                                <div class="date">${b.date} | ${b.size}</div>
                            </div>
                            <div class="actions">
                                <button class="restore" onclick="restoreBackupFile('${b.name}')">Restore</button>
                                <button class="delete-backup" onclick="deleteBackup('${b.name}')">Delete</button>
                            </div>
                        </div>
                    `).join('');
                } else {
                    container.innerHTML = '<p style="color: #718096;">No backups found. Create your first backup!</p>';
                }
            } catch (e) {
                container.innerHTML = '<p style="color: #718096;">No backups found. Create your first backup!</p>';
            }
        }

        async function loadStatus() {
            const container = document.getElementById('status-content');
            container.innerHTML = '<div class="loading-text">Loading...</div>';
            const data = await fetchAPI('status');
            container.innerHTML = data && !data.error ? '<pre>' + JSON.stringify(data, null, 2) + '</pre>' : 'Failed to load';
        }

        async function loadDebug() {
            const container = document.getElementById('debug-content');
            const token = await getToken();
            const health = await fetchAPI('health');
            const caches = await fetchAPI('caches');
            const rules = await fetchAPI('rules');
            const hasCache = localStorage.getItem(STORAGE_KEY) ? '✅' : '❌';
            container.innerHTML = `
                <div class="debug">
                    <strong>Token:</strong> ${token ? token.substring(0, 20) + '...' : '❌'}<br>
                    <strong>Health:</strong> ${health ? '✅' : '❌'}<br>
                    <strong>Caches:</strong> ${caches ? caches.total_caches + ' registered' : '❌'}<br>
                    <strong>Rules:</strong> ${rules && rules.rules ? rules.rules.length + ' defined' : '0'}<br>
                    <strong>Form Cache:</strong> ${hasCache}<br>
                    <strong>Categories:</strong> ${usingFallback ? 'Using fallback defaults' : 'Loaded from config'}<br>
                </div>
            `;
        }

        async function loadStats() {
            const data = await fetchAPI('caches');
            if (data && !data.error) {
                document.getElementById('cache-count').textContent = data.total_caches || 0;
                const rulesData = await fetchAPI('rules');
                document.getElementById('rule-count').textContent = rulesData?.rules?.length || 0;
                if (data.caches) {
                    document.getElementById('pattern-count').textContent = data.caches.patterns?.size || 0;
                    document.getElementById('sender-count').textContent = data.caches.senders?.size || 0;
                }
            }
        }

        async function clearAllCachesKeepRules() {
            openModal('Clear Caches (Keep Rules)', 
                'This will clear all learned patterns, sender cache, and processed tracker. Your user rules will be preserved. Continue?',
                async function() {
                    await fetchAPI('caches/clear', {
                        method: 'POST',
                        body: JSON.stringify({ cache_name: 'patterns' })
                    });
                    await fetchAPI('caches/clear', {
                        method: 'POST',
                        body: JSON.stringify({ cache_name: 'senders' })
                    });
                    await fetchAPI('caches/clear', {
                        method: 'POST',
                        body: JSON.stringify({ cache_name: 'processed' })
                    });
                    showToast('✅ Caches cleared (rules preserved)', 'success');
                    loadCaches();
                    loadStats();
                }
            );
        }

        async function clearAllCaches() {
            openModal('Clear All Caches', 
                '⚠️ This will clear ALL data including patterns, sender cache, processed tracker, AND user rules. This cannot be undone! Continue?',
                async function() {
                    await fetchAPI('caches/clear', {
                        method: 'POST',
                        body: JSON.stringify({ cache_name: 'all' })
                    });
                    showToast('✅ All caches cleared', 'success');
                    loadCaches();
                    loadStats();
                    loadRules();
                }
            );
        }

        async function createBackup() {
            showToast('Creating backup...', 'info');
            const result = await fetchAPI('backup/create', { method: 'POST' });
            if (result && !result.error) {
                showToast('✅ Backup created: ' + result.filename, 'success');
                loadBackups();
            } else {
                showToast('❌ Failed to create backup: ' + (result?.error || 'Unknown'), 'error');
            }
        }

        async function restoreBackupFile(filename) {
            openModal('Restore Backup', 
                `This will restore all data from backup: ${filename}. Current data will be overwritten. Continue?`,
                async function() {
                    showToast('Restoring backup...', 'info');
                    const result = await fetchAPI('backup/restore/' + filename, { method: 'POST' });
                    if (result && !result.error) {
                        showToast('✅ Backup restored successfully', 'success');
                        loadCaches();
                        loadStats();
                        loadRules();
                    } else {
                        showToast('❌ Failed to restore: ' + (result?.error || 'Unknown'), 'error');
                    }
                }
            );
        }

        async function deleteBackup(filename) {
            openModal('Delete Backup', 
                `Delete backup: ${filename}?`,
                async function() {
                    const result = await fetchAPI('backup/delete/' + filename, { method: 'DELETE' });
                    if (result && !result.error) {
                        showToast('✅ Backup deleted', 'success');
                        loadBackups();
                    } else {
                        showToast('❌ Failed to delete: ' + (result?.error || 'Unknown'), 'error');
                    }
                }
            );
        }

        async function restoreBackup(event) {
            const file = event.target.files[0];
            if (!file) return;
            
            const reader = new FileReader();
            reader.onload = async function(e) {
                try {
                    const data = JSON.parse(e.target.result);
                    openModal('Restore from File', 
                        `Restore from file: ${file.name} (${data.backup_date || 'unknown date'})? This will overwrite current data.`,
                        async function() {
                            const result = await fetchAPI('backup/restore', {
                                method: 'POST',
                                body: JSON.stringify(data)
                            });
                            if (result && !result.error) {
                                showToast('✅ Backup restored successfully', 'success');
                                loadCaches();
                                loadStats();
                                loadRules();
                                loadBackups();
                            } else {
                                showToast('❌ Failed to restore: ' + (result?.error || 'Unknown'), 'error');
                            }
                        }
                    );
                } catch (err) {
                    showToast('❌ Invalid backup file: ' + err.message, 'error');
                }
            };
            reader.readAsText(file);
            event.target.value = '';
        }

        async function createRule() {
            const sender = document.getElementById('rule-sender').value.trim();
            if (!sender) { showToast('Sender is required', 'error'); return; }
            
            const notes = document.getElementById('rule-notes').value.trim() || '';
            
            const data = {
                sender: sender,
                subject_pattern: document.getElementById('rule-subject').value.trim() || null,
                body_keywords: document.getElementById('rule-keywords').value.split(',').map(s => s.trim()).filter(Boolean),
                category: document.getElementById('rule-category').value,
                action: document.getElementById('rule-action').value,
                confidence: parseFloat(document.getElementById('rule-confidence').value) || 1.0,
                notes: notes
            };
            
            console.log('Creating rule with data:', data);
            
            const statusEl = document.getElementById('create-status');
            statusEl.textContent = 'Creating...';
            statusEl.style.color = '#667eea';
            
            const result = await fetchAPI('rules', { method: 'POST', body: JSON.stringify(data) });
            
            if (result && !result.error) {
                localStorage.removeItem(STORAGE_KEY);
                document.getElementById('cached-indicator').innerHTML = '';
                const ruleId = result.rule || 'Success';
                showToast('✅ Rule created: ' + ruleId, 'success');
                statusEl.textContent = '✅ Created! ID: ' + ruleId;
                statusEl.style.color = '#48bb78';
                document.getElementById('rule-sender').value = '';
                document.getElementById('rule-subject').value = '';
                document.getElementById('rule-keywords').value = '';
                document.getElementById('rule-notes').value = '';
                document.getElementById('rule-confidence').value = '1.0';
                const catSelect = document.getElementById('rule-category');
                const actionSelect = document.getElementById('rule-action');
                if (catSelect.options.length > 0) catSelect.selectedIndex = 0;
                if (actionSelect.options.length > 0) actionSelect.selectedIndex = 0;
                loadRules();
                loadStats();
            } else {
                saveFormToCache();
                showToast('❌ Failed: ' + (result?.error || 'Unknown'), 'error');
                statusEl.textContent = '❌ ' + (result?.error || 'Unknown');
                statusEl.style.color = '#fc8181';
            }
        }

        async function deleteRule(ruleId) {
            if (!ruleId || ruleId === 'N/A') {
                showToast('Invalid rule ID', 'error');
                return;
            }
            openModal('🗑️ Delete Rule', `Are you sure you want to delete rule: ${ruleId}?`, async function() {
                const result = await fetchAPI('rules/' + ruleId, { method: 'DELETE' });
                if (result && result.success) {
                    showToast('✅ Rule deleted: ' + ruleId, 'success');
                    loadRules();
                    loadStats();
                } else {
                    showToast('❌ Failed to delete: ' + (result?.error || 'Unknown'), 'error');
                }
            });
        }

        async function init() {
            if (isInitialized) return;
            isInitialized = true;
            
            await loadCategories();
            await loadStats();
            await loadRules();
            await loadBackups();
            if (document.getElementById('tab-create').classList.contains('active')) {
                loadFormFromCache();
            }
        }

        if (document.readyState === 'loading') {
            document.addEventListener('DOMContentLoaded', init);
        } else {
            init();
        }
    </script>
</body>
</html>
EOF

echo "✅ Updated UI with fixed notes field (rule-notes instead of rule-description)"