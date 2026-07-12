"""
OFFLINE-ONLINE SYNC MANAGER
Synchronizes offline-cached data with online systems
Ensures data consistency across online and offline operations
Bank-level security for data synchronization
"""

import json
import logging
from pathlib import Path
from datetime import datetime, timedelta
from typing import Dict, List, Tuple, Optional
import hashlib

logger = logging.getLogger(__name__)


class SyncManager:
    """Manage synchronization between offline and online modes"""
    
    # Sync configuration
    SYNC_METADATA_FILE = Path("data/sync/metadata.json")
    PENDING_SYNC_DIR = Path("data/sync/pending")
    SYNC_HISTORY_FILE = Path("data/sync/history.json")
    
    # Sync intervals
    AUTO_SYNC_INTERVAL_HOURS = 24
    MAX_PENDING_SYNCS = 1000
    
    def __init__(self):
        """Initialize sync manager"""
        self._initialize_sync_storage()
        logger.info("[v0] Sync Manager initialized")
    
    def _initialize_sync_storage(self):
        """Create sync storage directories"""
        for directory in [self.SYNC_METADATA_FILE.parent, 
                         self.PENDING_SYNC_DIR,
                         self.SYNC_HISTORY_FILE.parent]:
            directory.mkdir(parents=True, exist_ok=True)
    
    def queue_sync(self, data_type: str, data: Dict, priority: str = "normal") -> Tuple[bool, str]:
        """
        Queue data for synchronization when online
        
        Args:
            data_type: Type of data (enrollment, verification_log, etc.)
            data: Data to sync
            priority: Sync priority (low/normal/high)
        
        Returns:
            Tuple of (success, message)
        """
        try:
            sync_entry = {
                'id': self._generate_sync_id(),
                'type': data_type,
                'data': data,
                'priority': priority,
                'queued_at': datetime.utcnow().isoformat(),
                'synced': False,
                'sync_time': None,
                'checksum': self._compute_checksum(data)
            }
            
            # Save to pending sync directory
            sync_file = self.PENDING_SYNC_DIR / f"{sync_entry['id']}.json"
            with open(sync_file, 'w') as f:
                json.dump(sync_entry, f, indent=2)
            
            logger.info(f"[v0] Sync queued: {data_type} (priority: {priority})")
            return True, f"Data queued for sync: {sync_entry['id']}"
            
        except Exception as e:
            logger.error(f"[v0] Failed to queue sync: {e}")
            return False, f"Queue error: {type(e).__name__}"
    
    def get_pending_syncs(self, limit: Optional[int] = None) -> List[Dict]:
        """Get list of pending synchronizations"""
        try:
            pending = []
            
            for sync_file in sorted(self.PENDING_SYNC_DIR.glob("*.json")):
                with open(sync_file, 'r') as f:
                    sync_entry = json.load(f)
                
                if not sync_entry.get('synced', False):
                    pending.append(sync_entry)
            
            # Sort by priority (high first)
            priority_order = {'high': 0, 'normal': 1, 'low': 2}
            pending.sort(
                key=lambda x: (priority_order.get(x.get('priority', 'normal'), 1), x['queued_at'])
            )
            
            if limit:
                pending = pending[:limit]
            
            return pending
            
        except Exception as e:
            logger.error(f"[v0] Failed to get pending syncs: {e}")
            return []
    
    def mark_sync_complete(self, sync_id: str) -> bool:
        """Mark sync as complete"""
        try:
            sync_file = self.PENDING_SYNC_DIR / f"{sync_id}.json"
            
            if not sync_file.exists():
                logger.warning(f"[v0] Sync entry not found: {sync_id}")
                return False
            
            with open(sync_file, 'r') as f:
                sync_entry = json.load(f)
            
            sync_entry['synced'] = True
            sync_entry['sync_time'] = datetime.utcnow().isoformat()
            
            with open(sync_file, 'w') as f:
                json.dump(sync_entry, f, indent=2)
            
            # Add to history
            self._add_to_sync_history(sync_entry)
            
            logger.info(f"[v0] Sync marked complete: {sync_id}")
            return True
            
        except Exception as e:
            logger.error(f"[v0] Failed to mark sync complete: {e}")
            return False
    
    def cleanup_old_syncs(self, days_old: int = 30) -> int:
        """Remove old sync entries (default 30 days)"""
        try:
            cutoff_date = datetime.utcnow() - timedelta(days=days_old)
            deleted_count = 0
            
            for sync_file in self.PENDING_SYNC_DIR.glob("*.json"):
                try:
                    with open(sync_file, 'r') as f:
                        sync_entry = json.load(f)
                    
                    # Delete if synced and old
                    if sync_entry.get('synced', False):
                        sync_time = datetime.fromisoformat(sync_entry['sync_time'])
                        if sync_time < cutoff_date:
                            sync_file.unlink()
                            deleted_count += 1
                except Exception as e:
                    logger.warning(f"[v0] Error processing sync file {sync_file}: {e}")
            
            logger.info(f"[v0] Cleaned up {deleted_count} old sync entries")
            return deleted_count
            
        except Exception as e:
            logger.error(f"[v0] Cleanup error: {e}")
            return 0
    
    def get_sync_status(self) -> Dict:
        """Get overall sync status"""
        try:
            pending_syncs = self.get_pending_syncs()
            unsynced_count = sum(1 for s in pending_syncs if not s.get('synced', False))
            
            status = {
                'total_pending': len(pending_syncs),
                'unsynced': unsynced_count,
                'synced': len(pending_syncs) - unsynced_count,
                'pending_by_priority': self._count_by_priority(pending_syncs),
                'last_sync': self._get_last_sync_time(),
                'storage_size_mb': self._get_sync_storage_size() / (1024*1024)
            }
            
            return status
            
        except Exception as e:
            logger.error(f"[v0] Failed to get sync status: {e}")
            return {'error': str(e)}
    
    def _generate_sync_id(self) -> str:
        """Generate unique sync ID"""
        timestamp = datetime.utcnow().isoformat()
        unique_hash = hashlib.md5(timestamp.encode()).hexdigest()[:8]
        return f"sync_{timestamp.replace(':', '').replace('-', '')}_{unique_hash}"
    
    def _compute_checksum(self, data: Dict) -> str:
        """Compute checksum for data integrity"""
        try:
            data_str = json.dumps(data, sort_keys=True)
            return hashlib.sha256(data_str.encode()).hexdigest()
        except Exception as e:
            logger.error(f"[v0] Checksum computation error: {e}")
            return ""
    
    def _add_to_sync_history(self, sync_entry: Dict):
        """Add entry to sync history"""
        try:
            history = []
            if self.SYNC_HISTORY_FILE.exists():
                with open(self.SYNC_HISTORY_FILE, 'r') as f:
                    history = json.load(f)
            
            history.append({
                'id': sync_entry['id'],
                'type': sync_entry['type'],
                'sync_time': sync_entry['sync_time'],
                'checksum': sync_entry.get('checksum', '')
            })
            
            # Keep last 1000 entries
            history = history[-1000:]
            
            with open(self.SYNC_HISTORY_FILE, 'w') as f:
                json.dump(history, f, indent=2)
                
        except Exception as e:
            logger.error(f"[v0] Failed to add to sync history: {e}")
    
    def _count_by_priority(self, syncs: List[Dict]) -> Dict:
        """Count syncs by priority level"""
        counts = {'high': 0, 'normal': 0, 'low': 0}
        for sync in syncs:
            priority = sync.get('priority', 'normal')
            counts[priority] = counts.get(priority, 0) + 1
        return counts
    
    def _get_last_sync_time(self) -> Optional[str]:
        """Get time of last successful sync"""
        try:
            if self.SYNC_HISTORY_FILE.exists():
                with open(self.SYNC_HISTORY_FILE, 'r') as f:
                    history = json.load(f)
                
                if history:
                    return history[-1]['sync_time']
            
            return None
        except Exception as e:
            logger.error(f"[v0] Error getting last sync time: {e}")
            return None
    
    def _get_sync_storage_size(self) -> int:
        """Get total sync storage size in bytes"""
        try:
            total_size = 0
            for sync_file in self.PENDING_SYNC_DIR.glob("*.json"):
                total_size += sync_file.stat().st_size
            return total_size
        except Exception as e:
            logger.error(f"[v0] Error calculating sync storage: {e}")
            return 0
    
    def verify_sync_integrity(self, sync_id: str) -> Tuple[bool, str]:
        """Verify integrity of synced data"""
        try:
            sync_file = self.PENDING_SYNC_DIR / f"{sync_id}.json"
            
            if not sync_file.exists():
                return False, "Sync entry not found"
            
            with open(sync_file, 'r') as f:
                sync_entry = json.load(f)
            
            # Verify checksum
            current_checksum = self._compute_checksum(sync_entry['data'])
            stored_checksum = sync_entry.get('checksum', '')
            
            if current_checksum == stored_checksum:
                return True, "Integrity verified"
            else:
                return False, "Checksum mismatch - data may be corrupted"
                
        except Exception as e:
            logger.error(f"[v0] Integrity verification error: {e}")
            return False, f"Verification error: {type(e).__name__}"
