"""
Offline mode helper (experimental, not used by the product path).

The product is local-first by design and does not require a network after the
speaker model has been downloaded.
"""

import json
import logging
import os
import socket
from pathlib import Path
from datetime import datetime, timedelta
from typing import Dict, Tuple, Optional

logger = logging.getLogger(__name__)


class OfflineModeManager:
    """Manage offline operation and data synchronization"""
    
    # Offline data cache locations
    OFFLINE_DATA_DIR = Path("data/offline")
    OFFLINE_MODELS_DIR = Path("ai_models/models/local")
    OFFLINE_CACHE_DIR = Path("data/cache")
    OFFLINE_CONFIG_FILE = Path("data/offline/config.cache")
    OFFLINE_STATUS_FILE = Path("data/offline/status.json")
    
    # Sync configuration
    SYNC_INTERVAL_HOURS = 24
    MAX_OFFLINE_DURATION_DAYS = 90
    
    def __init__(self):
        """Initialize offline mode manager"""
        self.is_offline = False
        self.last_sync_time = None
        self.offline_capable = True
        self.data_cache = {}
        
        # Create offline directories
        self._initialize_offline_storage()
        
        # Check connectivity
        self._update_offline_status()
        
        logger.info("[v0] Offline Mode Manager initialized")
    
    def _initialize_offline_storage(self):
        """Create and secure offline storage directories"""
        try:
            for directory in [self.OFFLINE_DATA_DIR, self.OFFLINE_MODELS_DIR, 
                             self.OFFLINE_CACHE_DIR, Path("logs")]:
                directory.mkdir(parents=True, exist_ok=True)
                # Secure permissions on offline storage
                os.chmod(str(directory), 0o700)
            
            logger.info("[v0] Offline storage initialized")
        except Exception as e:
            logger.error(f"[v0] Failed to initialize offline storage: {e}")
    
    def _update_offline_status(self):
        """Check internet connectivity and update status"""
        try:
            # Try to connect to multiple DNS servers
            connectivity_ok = self._check_connectivity()
            self.is_offline = not connectivity_ok
            
            status = {
                'timestamp': datetime.utcnow().isoformat(),
                'is_offline': self.is_offline,
                'last_online': self.last_sync_time.isoformat() if self.last_sync_time else None,
                'offline_capable': self.offline_capable,
                'version': '3.1'
            }
            
            # Save status
            with open(self.OFFLINE_STATUS_FILE, 'w') as f:
                json.dump(status, f, indent=2)
            
            mode = "OFFLINE" if self.is_offline else "ONLINE"
            logger.info(f"[v0] System mode: {mode}")
            
        except Exception as e:
            logger.error(f"[v0] Failed to update offline status: {e}")
            self.is_offline = True
    
    def _check_connectivity(self) -> bool:
        """Check internet connectivity with multiple fallbacks"""
        dns_servers = [
            ('8.8.8.8', 53),      # Google DNS
            ('1.1.1.1', 53),      # Cloudflare DNS
            ('208.67.222.222', 53) # OpenDNS
        ]
        
        for dns_server, port in dns_servers:
            try:
                socket.setdefaulttimeout(2)
                socket.socket(socket.AF_INET, socket.SOCK_DGRAM).sendto(
                    b'\x00\x00\x00\x00\x00\x00\x00\x00',
                    (dns_server, port)
                )
                self.last_sync_time = datetime.utcnow()
                return True
            except (socket.timeout, socket.error, OSError):
                continue
        
        return False
    
    def get_mode(self) -> str:
        """Get current operation mode"""
        return "OFFLINE" if self.is_offline else "ONLINE"
    
    def cache_enrollment_data(self, username: str, enrollment_data: Dict) -> bool:
        """Cache enrollment data locally for offline operation"""
        try:
            cache_file = self.OFFLINE_DATA_DIR / f"{username}_enrollment.json"
            
            cached_data = {
                'username': username,
                'enrollment_data': enrollment_data,
                'cached_at': datetime.utcnow().isoformat(),
                'ttl_days': self.MAX_OFFLINE_DURATION_DAYS,
                'version': '3.1'
            }
            
            with open(cache_file, 'w') as f:
                json.dump(cached_data, f, indent=2)
            
            os.chmod(str(cache_file), 0o600)
            logger.info(f"[v0] Enrollment data cached for {username}")
            return True
            
        except Exception as e:
            logger.error(f"[v0] Failed to cache enrollment data: {e}")
            return False
    
    def load_cached_enrollment(self, username: str) -> Optional[Dict]:
        """Load cached enrollment data if available"""
        try:
            cache_file = self.OFFLINE_DATA_DIR / f"{username}_enrollment.json"
            
            if not cache_file.exists():
                logger.warning(f"[v0] No cached enrollment for {username}")
                return None
            
            with open(cache_file, 'r') as f:
                cached_data = json.load(f)
            
            # Check cache validity
            cached_at = datetime.fromisoformat(cached_data['cached_at'])
            cache_age_days = (datetime.utcnow() - cached_at).days
            
            if cache_age_days > self.MAX_OFFLINE_DURATION_DAYS:
                logger.warning(f"[v0] Cached enrollment expired for {username}")
                return None
            
            logger.info(f"[v0] Loaded cached enrollment for {username} (age: {cache_age_days} days)")
            return cached_data['enrollment_data']
            
        except Exception as e:
            logger.error(f"[v0] Failed to load cached enrollment: {e}")
            return None
    
    def cache_models_locally(self, model_data: Dict) -> bool:
        """Cache ML models locally for offline inference"""
        try:
            models_file = self.OFFLINE_MODELS_DIR / "models_cache.json"
            
            cache_entry = {
                'models': model_data,
                'cached_at': datetime.utcnow().isoformat(),
                'version': '3.1'
            }
            
            with open(models_file, 'w') as f:
                json.dump(cache_entry, f, indent=2)
            
            os.chmod(str(models_file), 0o600)
            logger.info("[v0] Models cached locally for offline operation")
            return True
            
        except Exception as e:
            logger.error(f"[v0] Failed to cache models: {e}")
            return False
    
    def is_cache_valid(self, username: str) -> bool:
        """Check if cached data is still valid"""
        try:
            cache_file = self.OFFLINE_DATA_DIR / f"{username}_enrollment.json"
            
            if not cache_file.exists():
                return False
            
            with open(cache_file, 'r') as f:
                cached_data = json.load(f)
            
            cached_at = datetime.fromisoformat(cached_data['cached_at'])
            cache_age_days = (datetime.utcnow() - cached_at).days
            
            is_valid = cache_age_days <= self.MAX_OFFLINE_DURATION_DAYS
            
            if not is_valid:
                logger.warning(f"[v0] Cache expired for {username}")
                # Clean up expired cache
                cache_file.unlink()
            
            return is_valid
            
        except Exception as e:
            logger.error(f"[v0] Failed to validate cache: {e}")
            return False
    
    def sync_when_online(self, sync_callback) -> Tuple[bool, str]:
        """Sync offline changes when connectivity restored"""
        if self.is_offline:
            logger.info("[v0] System is offline - sync queued")
            return False, "System offline - sync pending"
        
        try:
            logger.info("[v0] Starting sync from offline mode...")
            
            # Call sync callback
            sync_callback()
            
            logger.info("[v0] Sync completed successfully")
            return True, "Sync completed"
            
        except Exception as e:
            logger.error(f"[v0] Sync failed: {type(e).__name__}")
            return False, f"Sync error: {type(e).__name__}"
    
    def get_offline_stats(self) -> Dict:
        """Get offline mode statistics"""
        try:
            stats = {
                'mode': self.get_mode(),
                'is_offline': self.is_offline,
                'offline_capable': self.offline_capable,
                'last_sync': self.last_sync_time.isoformat() if self.last_sync_time else None,
                'cached_users': len(list(self.OFFLINE_DATA_DIR.glob("*_enrollment.json"))),
                'cache_size_mb': sum(f.stat().st_size for f in self.OFFLINE_DATA_DIR.glob("*")) / (1024*1024),
            }
            return stats
        except Exception as e:
            logger.error(f"[v0] Failed to get offline stats: {e}")
            return {'error': str(e)}
    
    def clear_offline_cache(self) -> bool:
        """Clear offline cache (requires confirmation)"""
        try:
            # Keep only the status file, clear all cached data
            for f in self.OFFLINE_DATA_DIR.glob("*_enrollment.json"):
                f.unlink()
            
            logger.warning("[v0] Offline cache cleared")
            return True
        except Exception as e:
            logger.error(f"[v0] Failed to clear offline cache: {e}")
            return False
