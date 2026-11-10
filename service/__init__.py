from __future__ import annotations
# service/__init__.py
"""
Service module for running MailTiday with backward-compatible service IDs.
"""

import platform
import sys
import logging

logger = logging.getLogger(__name__)

SYSTEM = platform.system()


def install_service():
    """Install the service for the current platform."""
    if SYSTEM == "Windows":
        from .windows_service import install_service as _install
    elif SYSTEM == "Linux":
        from .linux_service import install_service as _install
    elif SYSTEM == "Darwin":
        from .macos_service import install_service as _install
    else:
        print(f"❌ Unsupported platform: {SYSTEM}")
        return False
    
    return _install()


def uninstall_service():
    """Uninstall the service for the current platform."""
    if SYSTEM == "Windows":
        from .windows_service import uninstall_service as _uninstall
    elif SYSTEM == "Linux":
        from .linux_service import uninstall_service as _uninstall
    elif SYSTEM == "Darwin":
        from .macos_service import uninstall_service as _uninstall
    else:
        print(f"❌ Unsupported platform: {SYSTEM}")
        return False
    
    return _uninstall()


def start_service():
    """Start the service for the current platform."""
    if SYSTEM == "Windows":
        from .windows_service import start_service as _start
    elif SYSTEM == "Linux":
        # Linux uses systemctl
        import subprocess
        try:
            subprocess.run(["systemctl", "--user", "start", "gmail-agent.service"], check=True)
            return True
        except Exception as e:
            print(f"❌ Failed to start service: {e}")
            return False
    elif SYSTEM == "Darwin":
        import subprocess
        try:
            subprocess.run(["launchctl", "start", "com.gmail-agent.service"], check=True)
            return True
        except Exception as e:
            print(f"❌ Failed to start service: {e}")
            return False
    else:
        print(f"❌ Unsupported platform: {SYSTEM}")
        return False
    
    return _start()


def stop_service():
    """Stop the service for the current platform."""
    if SYSTEM == "Windows":
        from .windows_service import stop_service as _stop
    elif SYSTEM == "Linux":
        import subprocess
        try:
            subprocess.run(["systemctl", "--user", "stop", "gmail-agent.service"], check=True)
            return True
        except Exception as e:
            print(f"❌ Failed to stop service: {e}")
            return False
    elif SYSTEM == "Darwin":
        import subprocess
        try:
            subprocess.run(["launchctl", "stop", "com.gmail-agent.service"], check=True)
            return True
        except Exception as e:
            print(f"❌ Failed to stop service: {e}")
            return False
    else:
        print(f"❌ Unsupported platform: {SYSTEM}")
        return False
    
    return _stop()


def service_status():
    """Get the service status for the current platform."""
    if SYSTEM == "Windows":
        from .windows_service import service_status as _status
    elif SYSTEM == "Linux":
        from .linux_service import service_status as _status
    elif SYSTEM == "Darwin":
        from .macos_service import service_status as _status
    else:
        return {"name": "gmail-agent", "status": f"Unsupported platform: {SYSTEM}"}
    
    return _status()