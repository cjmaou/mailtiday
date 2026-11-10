from __future__ import annotations
# service/linux_service.py
"""
MailTiday Linux systemd service installation.
"""

import os
import sys
import subprocess
from pathlib import Path

logger = logging.getLogger(__name__)


def get_service_template() -> str:
    """Generate systemd unit file content."""
    exe_path = sys.executable
    script_path = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "main.py"))
    working_dir = os.path.dirname(script_path)
    user = os.getenv("USER", "root")
    
    return f"""[Unit]
Description=MailTiday Service
Documentation=https://github.com/your-repo/gmail-agent
After=network.target

[Service]
Type=simple
User={user}
WorkingDirectory={working_dir}
ExecStart={exe_path} {script_path} --service
Restart=on-failure
RestartSec=30
StandardOutput=journal
StandardError=journal
SyslogIdentifier=gmail-agent
Environment="PYTHONUNBUFFERED=1"

# Security hardening
ProtectSystem=strict
ProtectHome=true
PrivateTmp=true
NoNewPrivileges=true

[Install]
WantedBy=multi-user.target
"""


def install_service():
    """Install the systemd service."""
    try:
        # Check if systemd is available
        subprocess.run(["systemctl", "--version"], capture_output=True, check=True)
    except (subprocess.CalledProcessError, FileNotFoundError):
        print("❌ systemd not found. This system may not use systemd.")
        return False
    
    service_path = Path.home() / ".config" / "systemd" / "user" / "gmail-agent.service"
    service_path.parent.mkdir(parents=True, exist_ok=True)
    
    content = get_service_template()
    service_path.write_text(content)
    
    # Enable and start the service
    try:
        subprocess.run(["systemctl", "--user", "daemon-reload"], check=True)
        subprocess.run(["systemctl", "--user", "enable", "gmail-agent.service"], check=True)
        subprocess.run(["systemctl", "--user", "start", "gmail-agent.service"], check=True)
        print(f"✅ Service installed at {service_path}")
        return True
    except subprocess.CalledProcessError as e:
        print(f"❌ Failed to install service: {e}")
        return False


def uninstall_service():
    """Uninstall the systemd service."""
    try:
        subprocess.run(["systemctl", "--user", "stop", "gmail-agent.service"], check=True)
        subprocess.run(["systemctl", "--user", "disable", "gmail-agent.service"], check=True)
    except subprocess.CalledProcessError as e:
        print(f"⚠️ Failed to stop/disable service: {e}")
    
    service_path = Path.home() / ".config" / "systemd" / "user" / "gmail-agent.service"
    if service_path.exists():
        service_path.unlink()
        try:
            subprocess.run(["systemctl", "--user", "daemon-reload"], check=True)
        except subprocess.CalledProcessError as e:
            print(f"⚠️ Failed to reload systemd: {e}")
    
    print("✅ Service uninstalled")
    return True


def service_status():
    """Get service status."""
    try:
        result = subprocess.run(
            ["systemctl", "--user", "status", "gmail-agent.service"],
            capture_output=True,
            text=True
        )
        lines = result.stdout.strip().split("\n")
        for line in lines:
            if "Active:" in line:
                return {"name": "gmail-agent", "status": line.strip()}
        return {"name": "gmail-agent", "status": "Unknown"}
    except Exception as e:
        return {"name": "gmail-agent", "status": f"Error: {e}"}