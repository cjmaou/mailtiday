from __future__ import annotations
# service/macos_service.py
"""
MailTiday macOS launchd service installation; existing service IDs are retained.
"""

import os
import sys
import subprocess
from pathlib import Path

logger = logging.getLogger(__name__)


def get_plist_template() -> str:
    """Generate launchd plist file content."""
    exe_path = sys.executable
    script_path = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "main.py"))
    working_dir = os.path.dirname(script_path)
    
    return f"""<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
    <key>Label</key>
    <string>com.gmail-agent.service</string>
    
    <key>ProgramArguments</key>
    <array>
        <string>{exe_path}</string>
        <string>{script_path}</string>
        <string>--service</string>
    </array>
    
    <key>WorkingDirectory</key>
    <string>{working_dir}</string>
    
    <key>RunAtLoad</key>
    <true/>
    
    <key>KeepAlive</key>
    <true/>
    
    <key>StandardOutPath</key>
    <string>{working_dir}/logs/gmail-agent.stdout.log</string>
    
    <key>StandardErrorPath</key>
    <string>{working_dir}/logs/gmail-agent.stderr.log</string>
    
    <key>EnvironmentVariables</key>
    <dict>
        <key>PYTHONUNBUFFERED</key>
        <string>1</string>
    </dict>
</dict>
</plist>
"""


def install_service():
    """Install the launchd service."""
    service_name = "com.gmail-agent.service"
    plist_path = Path.home() / "Library" / "LaunchAgents" / f"{service_name}.plist"
    plist_path.parent.mkdir(parents=True, exist_ok=True)
    
    content = get_plist_template()
    plist_path.write_text(content)
    
    # Load the service
    try:
        subprocess.run(["launchctl", "load", str(plist_path)], check=True)
        print(f"✅ Service installed at {plist_path}")
        return True
    except subprocess.CalledProcessError as e:
        print(f"❌ Failed to install service: {e}")
        return False


def uninstall_service():
    """Uninstall the launchd service."""
    service_name = "com.gmail-agent.service"
    plist_path = Path.home() / "Library" / "LaunchAgents" / f"{service_name}.plist"
    
    # Unload first
    try:
        subprocess.run(["launchctl", "unload", str(plist_path)], check=True)
    except subprocess.CalledProcessError as e:
        print(f"⚠️ Failed to unload service: {e}")
    
    if plist_path.exists():
        plist_path.unlink()
    
    print("✅ Service uninstalled")
    return True


def service_status():
    """Get service status."""
    try:
        result = subprocess.run(
            ["launchctl", "list", "com.gmail-agent.service"],
            capture_output=True,
            text=True
        )
        if "PID" in result.stdout:
            return {"name": "com.gmail-agent.service", "status": "Running"}
        else:
            return {"name": "com.gmail-agent.service", "status": "Stopped"}
    except Exception as e:
        return {"name": "com.gmail-agent.service", "status": f"Error: {e}"}