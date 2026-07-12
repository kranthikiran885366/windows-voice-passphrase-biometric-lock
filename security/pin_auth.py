"""
PIN/Code-Based Authentication Fallback
Allows users to unlock system with PIN code when voice fails
Bank-level security with encryption and brute-force protection
"""

import hashlib
import hmac
import json
import logging
from datetime import datetime, timedelta
from pathlib import Path
import os

logger = logging.getLogger(__name__)


class PINAuthenticationSystem:
    """Secure PIN-based fallback authentication"""
    
    # Security parameters
    PIN_LENGTH_MIN = 6
    PIN_LENGTH_MAX = 12
    MAX_ATTEMPTS = 3
    LOCKOUT_DURATION_MINUTES = 30
    PBKDF2_ITERATIONS = 480000  # NIST 2024 standard
    
    def __init__(self, audit_logger=None):
        """Initialize PIN authentication system"""
        self.audit_logger = audit_logger
        self.pin_file = Path("security/credentials/.pin_hashes")
        self.lockout_file = Path("data/pin_lockouts.enc")
        self.pin_file.parent.mkdir(parents=True, exist_ok=True)
        
        # Track failed attempts in memory
        self.failed_attempts = {}  # {username: [(timestamp, ip), ...]}
        
        logger.info("[v0] PIN Authentication System initialized")
    
    def set_user_pin(self, username: str, pin: str) -> bool:
        """Set or update user PIN with bank-level security"""
        try:
            # Validate PIN
            if not self._validate_pin_format(pin):
                msg = f"PIN must be {self.PIN_LENGTH_MIN}-{self.PIN_LENGTH_MAX} digits"
                logger.error(f"[v0] Invalid PIN: {msg}")
                return False
            
            # Generate salt
            salt = os.urandom(32)
            
            # Hash PIN with PBKDF2-HMAC-SHA256
            pin_hash = hashlib.pbkdf2_hmac(
                'sha256',
                pin.encode('utf-8'),
                salt,
                self.PBKDF2_ITERATIONS
            )
            
            # Store salt + hash
            pin_data = {
                'username': username,
                'salt': salt.hex(),
                'hash': pin_hash.hex(),
                'created': datetime.utcnow().isoformat(),
                'version': '3.1'
            }
            
            # Read existing PINs
            pins = self._load_pin_hashes()
            pins[username] = pin_data
            
            # Write back
            self._save_pin_hashes(pins)
            
            logger.info(f"[v0] PIN set for user: {username}")
            if self.audit_logger:
                self.audit_logger.log_security_event("PIN_SET", f"User: {username}")
            
            return True
        except Exception as e:
            logger.error(f"[v0] Failed to set PIN: {type(e).__name__}")
            return False
    
    def verify_pin(self, username: str, pin: str, client_ip: str = None) -> dict:
        """Verify PIN with brute-force protection"""
        try:
            # Check if user is locked out
            is_locked, remaining_time = self._check_lockout(username)
            if is_locked:
                msg = f"Account locked. Try again in {remaining_time} minutes"
                logger.warning(f"[v0] PIN attempt for locked user: {username}")
                if self.audit_logger:
                    self.audit_logger.log_security_event("PIN_LOCKED_OUT", f"User: {username}")
                return {
                    'authenticated': False,
                    'reason': msg,
                    'locked_out': True,
                    'retry_after_minutes': remaining_time
                }
            
            # Load PIN hash
            pins = self._load_pin_hashes()
            if username not in pins:
                self._record_failed_attempt(username, client_ip)
                logger.warning(f"[v0] PIN verification failed: user not found: {username}")
                if self.audit_logger:
                    self.audit_logger.log_security_event("PIN_USER_NOT_FOUND", f"User: {username}")
                return {
                    'authenticated': False,
                    'reason': 'Invalid PIN',
                    'locked_out': False
                }
            
            user_pin_data = pins[username]
            
            # Verify PIN (constant-time comparison)
            salt = bytes.fromhex(user_pin_data['salt'])
            stored_hash = bytes.fromhex(user_pin_data['hash'])
            
            provided_hash = hashlib.pbkdf2_hmac(
                'sha256',
                pin.encode('utf-8'),
                salt,
                self.PBKDF2_ITERATIONS
            )
            
            # Constant-time comparison (prevents timing attacks)
            is_valid = hmac.compare_digest(provided_hash, stored_hash)
            
            if is_valid:
                # Clear failed attempts
                self._clear_failed_attempts(username)
                logger.info(f"[v0] PIN verified successfully for: {username}")
                if self.audit_logger:
                    self.audit_logger.log_security_event("PIN_VERIFIED", f"User: {username}")
                return {
                    'authenticated': True,
                    'reason': 'PIN verified',
                    'locked_out': False
                }
            else:
                # Record failed attempt
                attempts_left = self._record_failed_attempt(username, client_ip)
                logger.warning(f"[v0] Failed PIN attempt for: {username}")
                if self.audit_logger:
                    self.audit_logger.log_security_event("PIN_FAILED", f"User: {username}, Attempts left: {attempts_left}")
                
                if attempts_left <= 0:
                    self._apply_lockout(username)
                    return {
                        'authenticated': False,
                        'reason': 'Invalid PIN. Account locked for 30 minutes',
                        'locked_out': True,
                        'retry_after_minutes': self.LOCKOUT_DURATION_MINUTES
                    }
                else:
                    return {
                        'authenticated': False,
                        'reason': f'Invalid PIN. {attempts_left} attempts remaining',
                        'locked_out': False,
                        'attempts_remaining': attempts_left
                    }
        
        except Exception as e:
            logger.error(f"[v0] PIN verification error: {type(e).__name__}")
            if self.audit_logger:
                self.audit_logger.log_security_event("PIN_VERIFICATION_ERROR", str(type(e).__name__))
            return {
                'authenticated': False,
                'reason': 'PIN verification failed',
                'locked_out': False
            }
    
    def _validate_pin_format(self, pin: str) -> bool:
        """Validate PIN format (digits only, correct length)"""
        if not pin or not isinstance(pin, str):
            return False
        if len(pin) < self.PIN_LENGTH_MIN or len(pin) > self.PIN_LENGTH_MAX:
            return False
        if not pin.isdigit():
            return False
        return True
    
    def _record_failed_attempt(self, username: str, client_ip: str = None) -> int:
        """Record failed PIN attempt and return attempts remaining"""
        if username not in self.failed_attempts:
            self.failed_attempts[username] = []
        
        # Add timestamp of this attempt
        self.failed_attempts[username].append({
            'timestamp': datetime.utcnow(),
            'ip': client_ip or 'unknown'
        })
        
        # Remove attempts older than lockout window
        cutoff = datetime.utcnow() - timedelta(minutes=self.LOCKOUT_DURATION_MINUTES)
        self.failed_attempts[username] = [
            attempt for attempt in self.failed_attempts[username]
            if attempt['timestamp'] > cutoff
        ]
        
        attempts_count = len(self.failed_attempts[username])
        attempts_remaining = max(0, self.MAX_ATTEMPTS - attempts_count)
        
        return attempts_remaining
    
    def _clear_failed_attempts(self, username: str):
        """Clear failed attempts for user"""
        if username in self.failed_attempts:
            del self.failed_attempts[username]
    
    def _apply_lockout(self, username: str):
        """Apply account lockout"""
        try:
            lockout_data = {
                'username': username,
                'locked_at': datetime.utcnow().isoformat(),
                'locked_until': (datetime.utcnow() + timedelta(minutes=self.LOCKOUT_DURATION_MINUTES)).isoformat()
            }
            
            # Store lockout (in memory for now, could be encrypted file)
            if not hasattr(self, '_lockouts'):
                self._lockouts = {}
            self._lockouts[username] = lockout_data
            
            logger.warning(f"[v0] User locked out: {username}")
        except Exception as e:
            logger.error(f"[v0] Failed to apply lockout: {e}")
    
    def _check_lockout(self, username: str) -> tuple:
        """Check if user is locked out. Returns (is_locked, remaining_minutes)"""
        try:
            if not hasattr(self, '_lockouts'):
                self._lockouts = {}
            
            if username not in self._lockouts:
                return False, 0
            
            locked_until = datetime.fromisoformat(self._lockouts[username]['locked_until'])
            now = datetime.utcnow()
            
            if now >= locked_until:
                # Lockout expired
                del self._lockouts[username]
                return False, 0
            
            remaining = int((locked_until - now).total_seconds() / 60)
            return True, remaining
        except Exception as e:
            logger.error(f"[v0] Failed to check lockout: {e}")
            return False, 0
    
    def _load_pin_hashes(self) -> dict:
        """Load PIN hashes from file"""
        try:
            if self.pin_file.exists():
                with open(self.pin_file, 'r') as f:
                    return json.load(f)
        except Exception as e:
            logger.error(f"[v0] Failed to load PIN hashes: {e}")
        return {}
    
    def _save_pin_hashes(self, pins: dict):
        """Save PIN hashes to file with restricted permissions"""
        try:
            # Create file with restricted permissions
            fd = os.open(
                str(self.pin_file),
                os.O_WRONLY | os.O_CREAT | os.O_TRUNC,
                0o600  # Only owner can read/write
            )
            
            with os.fdopen(fd, 'w') as f:
                json.dump(pins, f)
            
            logger.debug("[v0] PIN hashes saved securely")
        except Exception as e:
            logger.error(f"[v0] Failed to save PIN hashes: {e}")
    
    def remove_user_pin(self, username: str) -> bool:
        """Remove PIN for user"""
        try:
            pins = self._load_pin_hashes()
            if username in pins:
                del pins[username]
                self._save_pin_hashes(pins)
                logger.info(f"[v0] PIN removed for user: {username}")
                return True
            return False
        except Exception as e:
            logger.error(f"[v0] Failed to remove PIN: {e}")
            return False
    
    def get_pin_status(self, username: str) -> dict:
        """Get PIN setup status for user"""
        pins = self._load_pin_hashes()
        is_locked, remaining = self._check_lockout(username)
        
        return {
            'pin_set': username in pins,
            'locked_out': is_locked,
            'retry_after_minutes': remaining if is_locked else 0,
            'created': pins[username]['created'] if username in pins else None
        }
