"""
Offline verification helper (experimental, not used by the product path).

The production pipeline in ``voice_auth.verification_pipeline`` already runs
fully offline; this module is kept for reference.
"""

import numpy as np
import logging
from pathlib import Path
from datetime import datetime, timedelta
from typing import Dict, Tuple, Optional
import json

logger = logging.getLogger(__name__)


class OfflineVerifier:
    """Perform speaker verification using offline-cached data"""
    
    # Verification thresholds
    SIMILARITY_THRESHOLD = 0.85
    LIVENESS_THRESHOLD = 0.75
    CONFIDENCE_THRESHOLD = 0.80
    
    # Cache configuration
    OFFLINE_DATA_DIR = Path("data/offline")
    MAX_OFFLINE_ATTEMPTS = 3
    ATTEMPT_LOCKOUT_MINUTES = 30
    
    def __init__(self):
        """Initialize offline verifier"""
        self.attempt_log_file = self.OFFLINE_DATA_DIR / "verification_attempts.json"
        self.lockout_file = self.OFFLINE_DATA_DIR / "lockout_status.json"
        self.OFFLINE_DATA_DIR.mkdir(parents=True, exist_ok=True)
        logger.info("[v0] Offline Verifier initialized")
    
    def verify_speaker_offline(self, username: str, live_embedding: np.ndarray,
                               cached_embedding: np.ndarray) -> Dict:
        """
        Verify speaker using cached embeddings (offline operation)
        
        Args:
            username: User to verify
            live_embedding: New speaker embedding
            cached_embedding: Cached reference embedding
        
        Returns:
            Dict with verification results
        """
        try:
            # Check lockout status first
            is_locked, lockout_msg = self._check_lockout(username)
            if is_locked:
                logger.warning(f"[v0] User {username} is locked out: {lockout_msg}")
                return {
                    'authenticated': False,
                    'confidence': 0.0,
                    'reason': f'Account locked: {lockout_msg}',
                    'offline': True
                }
            
            # Compute similarity between embeddings
            similarity = self._compute_cosine_similarity(live_embedding, cached_embedding)
            
            # Simple liveness check (variance in embeddings)
            liveness_score = self._estimate_liveness(live_embedding)
            
            # Compute overall confidence
            confidence = (similarity + liveness_score) / 2
            
            # Make decision
            is_authenticated = (
                similarity >= self.SIMILARITY_THRESHOLD and
                liveness_score >= self.LIVENESS_THRESHOLD and
                confidence >= self.CONFIDENCE_THRESHOLD
            )
            
            result = {
                'authenticated': is_authenticated,
                'confidence': float(confidence),
                'similarity_score': float(similarity),
                'liveness_score': float(liveness_score),
                'reason': self._get_verification_reason(similarity, liveness_score, confidence),
                'offline': True,
                'timestamp': datetime.utcnow().isoformat()
            }
            
            # Log attempt
            self._log_verification_attempt(username, result)
            
            # Track failures for lockout
            if not is_authenticated:
                self._record_failed_attempt(username)
            else:
                self._clear_failed_attempts(username)
            
            logger.info(f"[v0] Offline verification for {username}: {result['authenticated']}")
            return result
            
        except Exception as e:
            logger.error(f"[v0] Offline verification error: {type(e).__name__}")
            return {
                'authenticated': False,
                'confidence': 0.0,
                'reason': f'Verification error: {type(e).__name__}',
                'offline': True
            }
    
    def _compute_cosine_similarity(self, embedding1: np.ndarray, 
                                   embedding2: np.ndarray) -> float:
        """Compute cosine similarity between two embeddings"""
        try:
            # Normalize embeddings
            norm1 = np.linalg.norm(embedding1)
            norm2 = np.linalg.norm(embedding2)
            
            if norm1 == 0 or norm2 == 0:
                return 0.0
            
            normalized1 = embedding1 / norm1
            normalized2 = embedding2 / norm2
            
            # Compute cosine similarity
            similarity = np.dot(normalized1, normalized2)
            return float(np.clip(similarity, -1.0, 1.0))
            
        except Exception as e:
            logger.error(f"[v0] Similarity computation error: {e}")
            return 0.0
    
    def _estimate_liveness(self, embedding: np.ndarray) -> float:
        """Estimate liveness from embedding characteristics"""
        try:
            # Liveness indicators:
            # 1. Non-zero variance (not a flat embedding)
            variance = float(np.var(embedding))
            
            # 2. Reasonable magnitude
            magnitude = float(np.linalg.norm(embedding))
            
            # 3. Not all zeros
            has_content = np.count_nonzero(embedding) > len(embedding) * 0.5
            
            # Compute liveness score
            variance_score = min(variance, 1.0)
            magnitude_score = 1.0 if 0.5 < magnitude < 2.0 else 0.5
            content_score = 1.0 if has_content else 0.0
            
            liveness = (variance_score + magnitude_score + content_score) / 3
            return float(np.clip(liveness, 0.0, 1.0))
            
        except Exception as e:
            logger.error(f"[v0] Liveness estimation error: {e}")
            return 0.5
    
    def _get_verification_reason(self, similarity: float, liveness: float, 
                                 confidence: float) -> str:
        """Generate human-readable verification reason"""
        if similarity < self.SIMILARITY_THRESHOLD:
            return "Voiceprint does not match (offline mode)"
        elif liveness < self.LIVENESS_THRESHOLD:
            return "Liveness check failed - possible replay attack"
        elif confidence < self.CONFIDENCE_THRESHOLD:
            return "Confidence too low for authentication"
        else:
            return "Voiceprint verified (offline mode)"
    
    def _log_verification_attempt(self, username: str, result: Dict):
        """Log verification attempt for audit trail"""
        try:
            attempt = {
                'username': username,
                'timestamp': datetime.utcnow().isoformat(),
                'authenticated': result['authenticated'],
                'confidence': result['confidence'],
                'offline': True
            }
            
            attempts = []
            if self.attempt_log_file.exists():
                with open(self.attempt_log_file, 'r') as f:
                    attempts = json.load(f)
            
            # Keep last 100 attempts
            attempts.append(attempt)
            attempts = attempts[-100:]
            
            with open(self.attempt_log_file, 'w') as f:
                json.dump(attempts, f, indent=2)
                
        except Exception as e:
            logger.error(f"[v0] Failed to log verification attempt: {e}")
    
    def _record_failed_attempt(self, username: str):
        """Record failed attempt for lockout mechanism"""
        try:
            lockout_data = {}
            if self.lockout_file.exists():
                with open(self.lockout_file, 'r') as f:
                    lockout_data = json.load(f)
            
            if username not in lockout_data:
                lockout_data[username] = {'attempts': 0, 'locked_until': None}
            
            lockout_data[username]['attempts'] += 1
            
            # Lock after MAX_OFFLINE_ATTEMPTS
            if lockout_data[username]['attempts'] >= self.MAX_OFFLINE_ATTEMPTS:
                lockout_until = datetime.utcnow() + timedelta(minutes=self.ATTEMPT_LOCKOUT_MINUTES)
                lockout_data[username]['locked_until'] = lockout_until.isoformat()
                logger.warning(f"[v0] Account {username} locked after failed attempts")
            
            with open(self.lockout_file, 'w') as f:
                json.dump(lockout_data, f, indent=2)
                
        except Exception as e:
            logger.error(f"[v0] Failed to record failed attempt: {e}")
    
    def _clear_failed_attempts(self, username: str):
        """Clear failed attempts after successful authentication"""
        try:
            lockout_data = {}
            if self.lockout_file.exists():
                with open(self.lockout_file, 'r') as f:
                    lockout_data = json.load(f)
            
            if username in lockout_data:
                lockout_data[username] = {'attempts': 0, 'locked_until': None}
                
                with open(self.lockout_file, 'w') as f:
                    json.dump(lockout_data, f, indent=2)
                
                logger.info(f"[v0] Failed attempts cleared for {username}")
                
        except Exception as e:
            logger.error(f"[v0] Failed to clear attempts: {e}")
    
    def _check_lockout(self, username: str) -> Tuple[bool, str]:
        """Check if user is locked out"""
        try:
            if not self.lockout_file.exists():
                return False, ""
            
            with open(self.lockout_file, 'r') as f:
                lockout_data = json.load(f)
            
            if username not in lockout_data:
                return False, ""
            
            user_lockout = lockout_data[username]
            
            if user_lockout['locked_until']:
                locked_until = datetime.fromisoformat(user_lockout['locked_until'])
                
                if datetime.utcnow() < locked_until:
                    remaining = (locked_until - datetime.utcnow()).total_seconds()
                    return True, f"Locked for {int(remaining)} seconds"
                else:
                    # Unlock
                    user_lockout['attempts'] = 0
                    user_lockout['locked_until'] = None
                    with open(self.lockout_file, 'w') as f:
                        json.dump(lockout_data, f, indent=2)
            
            return False, ""
            
        except Exception as e:
            logger.error(f"[v0] Lockout check error: {e}")
            return False, ""
    
    def get_offline_stats(self, username: Optional[str] = None) -> Dict:
        """Get offline verification statistics"""
        try:
            stats = {
                'total_attempts': 0,
                'successful_verifications': 0,
                'failed_attempts': 0,
                'users': {}
            }
            
            if self.attempt_log_file.exists():
                with open(self.attempt_log_file, 'r') as f:
                    attempts = json.load(f)
                
                stats['total_attempts'] = len(attempts)
                stats['successful_verifications'] = sum(
                    1 for a in attempts if a.get('authenticated', False)
                )
                stats['failed_attempts'] = sum(
                    1 for a in attempts if not a.get('authenticated', False)
                )
                
                # Per-user stats
                if username:
                    user_attempts = [a for a in attempts if a['username'] == username]
                    stats['users'][username] = {
                        'total': len(user_attempts),
                        'successful': sum(1 for a in user_attempts if a.get('authenticated')),
                        'failed': sum(1 for a in user_attempts if not a.get('authenticated'))
                    }
            
            return stats
            
        except Exception as e:
            logger.error(f"[v0] Failed to get offline stats: {e}")
            return {'error': str(e)}
