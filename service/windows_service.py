from __future__ import annotations
# service/windows_service.py
"""
MailTiday Windows Service implementation using pywin32.
"""

import logging
import sys
import os
from pathlib import Path

try:
    import win32serviceutil
    import win32service
    import win32event
    import servicemanager
except ImportError:
    # pywin32 not available - provide stub for non-Windows platforms
    win32serviceutil = None
    win32service = None
    win32event = None
    servicemanager = None

from .core import get_service, configure_logging

logger = logging.getLogger(__name__)

SERVICE_NAME = "GmailAgent"
SERVICE_DISPLAY_NAME = "MailTiday Service"
SERVICE_DESCRIPTION = "MailTiday local AI email assistant for inbox organization and estimated expense records"


class GmailAgentService:
    """Windows service wrapper for the Gmail agent."""
    
    def __init__(self):
        if win32serviceutil is None:
            raise ImportError("pywin32 is required for Windows service")
        
        self._service = None
        self._stop_event = None
    
    def _svc_run(self):
        """Service main loop."""
        self._stop_event = win32event.CreateEvent(None, 0, 0, None)
        win32event.WaitForSingleObject(self._stop_event, win32event.INFINITE)
    
    def _svc_stop(self):
        """Stop the service."""
        if self._stop_event:
            win32event.SetEvent(self._stop_event)
        
        if self._service:
            self._service.stop()
    
    def _svc_handle(self):
        """Windows service entry point."""
        servicemanager.LogMsg(
            servicemanager.EVENTLOG_INFORMATION_TYPE,
            servicemanager.PYS_SERVICE_STARTED,
            (SERVICE_NAME, '')
        )
        
        # Initialize service
        self._service = get_service()
        if not self._service.initialize():
            servicemanager.LogMsg(
                servicemanager.EVENTLOG_ERROR_TYPE,
                servicemanager.PYS_SERVICE_STOPPED,
                (SERVICE_NAME, 'Service initialization failed')
            )
            return
        
        # Run once at startup
        try:
            self._service.run_once(max_results=50)
        except Exception as e:
            logger.error(f"Initial run failed: {e}")
        
        # Start mailbox polling
        try:
            self._service.start_idle()
        except Exception as e:
            logger.error(f"Gmail polling failed: {e}")
            return
        
        self._svc_run()
    
    # Windows service framework expects these methods
    def SvcDoRun(self):
        """Called by the service framework."""
        self._svc_handle()
    
    def SvcStop(self):
        """Called by the service framework to stop the service."""
        self._svc_stop()


def install_service():
    """Install the Windows service."""
    if win32serviceutil is None:
        print("❌ pywin32 not available. Run: pip install pywin32")
        return False
    
    try:
        module_path = os.path.abspath(__file__)
        win32serviceutil.InstallService(
            pythonClassString=f"{module_path}.GmailAgentService",
            serviceName=SERVICE_NAME,
            displayName=SERVICE_DISPLAY_NAME,
            description=SERVICE_DESCRIPTION,
            startType=win32service.SERVICE_AUTO_START,
            exeName=sys.executable
        )
        print(f"✅ Service '{SERVICE_NAME}' installed successfully")
        return True
    except Exception as e:
        print(f"❌ Failed to install service: {e}")
        return False


def uninstall_service():
    """Uninstall the Windows service."""
    if win32serviceutil is None:
        print("❌ pywin32 not available")
        return False
    
    try:
        win32serviceutil.RemoveService(SERVICE_NAME)
        print(f"✅ Service '{SERVICE_NAME}' uninstalled successfully")
        return True
    except Exception as e:
        print(f"❌ Failed to uninstall service: {e}")
        return False


def start_service():
    """Start the Windows service."""
    if win32serviceutil is None:
        print("❌ pywin32 not available")
        return False
    
    try:
        win32serviceutil.StartService(SERVICE_NAME)
        print(f"✅ Service '{SERVICE_NAME}' started successfully")
        return True
    except Exception as e:
        print(f"❌ Failed to start service: {e}")
        return False


def stop_service():
    """Stop the Windows service."""
    if win32serviceutil is None:
        print("❌ pywin32 not available")
        return False
    
    try:
        win32serviceutil.StopService(SERVICE_NAME)
        print(f"✅ Service '{SERVICE_NAME}' stopped successfully")
        return True
    except Exception as e:
        print(f"❌ Failed to stop service: {e}")
        return False


def service_status():
    """Get service status."""
    if win32serviceutil is None:
        print("❌ pywin32 not available")
        return None
    
    try:
        status = win32serviceutil.QueryServiceStatus(SERVICE_NAME)
        status_codes = {
            win32service.SERVICE_STOPPED: "Stopped",
            win32service.SERVICE_START_PENDING: "Start Pending",
            win32service.SERVICE_STOP_PENDING: "Stop Pending",
            win32service.SERVICE_RUNNING: "Running",
            win32service.SERVICE_CONTINUE_PENDING: "Continue Pending",
            win32service.SERVICE_PAUSE_PENDING: "Pause Pending",
            win32service.SERVICE_PAUSED: "Paused",
        }
        return {
            "name": SERVICE_NAME,
            "status": status_codes.get(status[1], "Unknown"),
            "pid": status[2]
        }
    except Exception as e:
        print(f"❌ Failed to get service status: {e}")
        return None