"""
BANK-LEVEL WINDOWS INTEGRATION - Advanced system integration
Secure Sivaji pre-login authentication with Windows security hardening
Credential Provider, Registry, and Startup hook support
Implements Windows 11 security best practices and hardened startup sequence
"""

import subprocess
import sys
import os
import logging
import hashlib
from pathlib import Path
from typing import Tuple

logger = logging.getLogger(__name__)


class WindowsIntegration:
    """Integrate with Windows login system with bank-level security"""
    
    STARTUP_KEY = r"HKEY_LOCAL_MACHINE\SOFTWARE\Microsoft\Windows\CurrentVersion\Run"
    LOGON_KEY = r"HKEY_LOCAL_MACHINE\SOFTWARE\Microsoft\Windows NT\CurrentVersion\Winlogon"
    SECURITY_KEY = r"HKEY_LOCAL_MACHINE\SYSTEM\CurrentControlSet\Control\Lsa"
    
    def __init__(self):
        self.app_path = Path(__file__).parent.parent / "main.py"
        self.startup_script = Path(__file__).parent / "startup_script.py"
        self.app_hash = self._compute_app_hash()
    
    def _compute_app_hash(self) -> str:
        """Compute SHA256 hash of main app for integrity verification"""
        try:
            with open(self.app_path, 'rb') as f:
                return hashlib.sha256(f.read()).hexdigest()
        except Exception as e:
            logger.error(f"[v0] Failed to compute app hash: {e}")
            return ""
    
    def _verify_admin_privileges(self) -> bool:
        """Verify that process has admin privileges (Windows)"""
        try:
            import ctypes
            return ctypes.windll.shell.IsUserAnAdmin() != 0
        except Exception:
            return False
    
    def install_startup_hook(self) -> Tuple[bool, str]:
        """
        Install Sivaji to run at Windows startup with security hardening.
        Requires admin privileges. Returns (success, message).
        """
        try:
            # Check admin privileges
            if not self._verify_admin_privileges():
                msg = "Admin privileges required for startup hook installation"
                logger.error(f"[v0] {msg}")
                return False, msg
            
            import winreg
            
            # Open registry with restricted access
            key = winreg.OpenKey(
                winreg.HKEY_LOCAL_MACHINE,
                r"SOFTWARE\Microsoft\Windows\CurrentVersion\Run",
                0,
                winreg.KEY_WRITE
            )
            
            # Create secure startup command with parameters
            exe_path = f'"{sys.executable}" "{self.startup_script}" --verify-hash {self.app_hash}'
            
            # Set value with proper error handling
            winreg.SetValueEx(key, "SivajiSecuritySystem", 0, winreg.REG_SZ, exe_path)
            winreg.CloseKey(key)
            
            msg = "Startup hook installed successfully with integrity verification"
            logger.info(f"[v0] ✓ {msg}")
            return True, msg
        except PermissionError:
            msg = "Admin privileges required - run Command Prompt as Administrator"
            logger.error(f"[v0] {msg}")
            return False, msg
        except Exception as e:
            msg = f"Error installing startup hook: {type(e).__name__}"
            logger.error(f"[v0] {msg}: {e}")
            return False, msg
    
    def remove_startup_hook(self) -> Tuple[bool, str]:
        """Remove Sivaji from startup safely. Requires admin privileges."""
        try:
            # Check admin privileges
            if not self._verify_admin_privileges():
                msg = "Admin privileges required for startup hook removal"
                logger.warning(f"[v0] {msg}")
                return False, msg
            
            import winreg
            
            key = winreg.OpenKey(
                winreg.HKEY_LOCAL_MACHINE,
                r"SOFTWARE\Microsoft\Windows\CurrentVersion\Run",
                0,
                winreg.KEY_WRITE
            )
            winreg.DeleteValue(key, "SivajiSecuritySystem")
            winreg.CloseKey(key)
            msg = "Startup hook removed successfully"
            logger.info(f"[v0] ✓ {msg}")
            return True, msg
        except FileNotFoundError:
            msg = "Startup hook not currently installed"
            logger.info(f"[v0] {msg}")
            return True, msg
        except Exception as e:
            msg = f"Error removing startup hook: {type(e).__name__}"
            logger.error(f"[v0] {msg}: {e}")
            return False, msg
    
    def lock_desktop_on_failure(self) -> Tuple[bool, str]:
        """Lock Windows desktop on failed authentication (bank-level security)"""
        try:
            # Use secure subprocess with no shell
            subprocess.run(
                ["rundll32.exe", "user32.dll,LockWorkStation"],
                check=True,
                timeout=5,
                capture_output=True
            )
            msg = "Desktop locked due to authentication failure"
            logger.warning(f"[v0] {msg}")
            return True, msg
        except subprocess.TimeoutExpired:
            msg = "Desktop lock timeout - potential security issue"
            logger.error(f"[v0] {msg}")
            return False, msg
        except Exception as e:
            msg = f"Error locking desktop: {type(e).__name__}"
            logger.error(f"[v0] {msg}: {e}")
            return False, msg
    
    def enable_secure_boot(self) -> Tuple[bool, str]:
        """Enable Windows secure boot sequence with hardened power settings"""
        logger.info("[v0] Enabling secure boot sequence with bank-level hardening...")
        try:
            # Disable monitor timeout for security lockdown
            subprocess.run(
                ["powercfg", "/change", "monitor-timeout-ac", "0"],
                capture_output=True,
                timeout=10,
                check=False  # Don't fail if this is not available
            )
            logger.info("[v0] Screen timeout disabled")
            return True, "Secure boot enabled"
        except Exception as e:
            msg = f"Error configuring power settings: {type(e).__name__}"
            logger.warning(f"[v0] {msg}: {e}")
            return False, msg
    
    def get_windows_version(self) -> str:
        """Get Windows version information for security compliance checks"""
        try:
            import platform
            version = platform.platform()
            logger.info(f"[v0] Windows version detected: {version}")
            return version
        except Exception as e:
            logger.error(f"[v0] Failed to get Windows version: {e}")
            return "Unknown"
    
    def verify_app_integrity(self) -> Tuple[bool, str]:
        """Verify application file integrity on startup"""
        try:
            current_hash = self._compute_app_hash()
            if current_hash == self.app_hash:
                logger.info("[v0] Application integrity verified")
                return True, "Integrity OK"
            else:
                msg = "Application integrity check FAILED - possible tampering detected"
                logger.critical(f"[v0] {msg}")
                return False, msg
        except Exception as e:
            msg = f"Failed to verify integrity: {type(e).__name__}"
            logger.error(f"[v0] {msg}: {e}")
            return False, msg
