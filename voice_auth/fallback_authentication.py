"""
Fallback Authentication Handler
Manages authentication flow: Voice → PIN fallback when voice fails
Seamless user experience with security maintained
"""

import logging
from typing import Dict
from datetime import datetime

logger = logging.getLogger(__name__)


class FallbackAuthenticationHandler:
    """Handle authentication with fallback mechanism"""
    
    def __init__(self, voice_verifier, pin_auth_system, audit_logger=None):
        """
        Initialize fallback handler
        
        Args:
            voice_verifier: Voice biometric verifier
            pin_auth_system: PIN authentication system
            audit_logger: Audit logging system
        """
        self.voice_verifier = voice_verifier
        self.pin_auth = pin_auth_system
        self.audit_logger = audit_logger
        self.auth_attempts = {}  # Track authentication flow per user
        
        logger.info("[v0] Fallback Authentication Handler initialized")
    
    def authenticate(self, username: str, voice_data=None, pin_code=None, 
                    client_ip: str = None, enable_fallback: bool = True) -> Dict:
        """
        Authenticate user with fallback support
        
        Authentication flow:
        1. Try voice authentication
        2. If voice fails and enable_fallback=True, allow PIN entry
        3. PIN verification unlocks system
        
        Args:
            username: Username to authenticate
            voice_data: Voice audio data (optional, for voice attempt)
            pin_code: PIN code entered (optional, for fallback)
            client_ip: Client IP for logging
            enable_fallback: Allow PIN fallback if voice fails
        
        Returns:
            {
                'authenticated': bool,
                'method': 'voice' | 'pin' | 'failed',
                'reason': str,
                'confidence': float (0-1),
                'fallback_available': bool,
                'next_step': str,  # 'voice' | 'pin' | 'locked' | 'success'
                'attempts_remaining': int (for PIN)
            }
        """
        
        try:
            # Initialize attempt tracking
            if username not in self.auth_attempts:
                self.auth_attempts[username] = {
                    'started': datetime.utcnow(),
                    'voice_attempts': 0,
                    'pin_attempts': 0,
                    'failed': False
                }
            
            attempt = self.auth_attempts[username]
            
            # If PIN provided, try PIN authentication
            if pin_code:
                return self._verify_pin_attempt(username, pin_code, attempt, client_ip)
            
            # Try voice authentication
            if voice_data:
                return self._verify_voice_attempt(username, voice_data, attempt, 
                                                  enable_fallback, client_ip)
            
            # Neither voice nor PIN provided - prompt for voice
            return {
                'authenticated': False,
                'method': 'none',
                'reason': 'No authentication data provided',
                'fallback_available': enable_fallback,
                'next_step': 'voice',
                'confidence': 0.0
            }
        
        except Exception as e:
            logger.error(f"[v0] Authentication error: {type(e).__name__}")
            if self.audit_logger:
                self.audit_logger.log_security_event("AUTH_ERROR", f"User: {username}, Error: {type(e).__name__}")
            
            return {
                'authenticated': False,
                'method': 'error',
                'reason': 'Authentication system error',
                'fallback_available': False,
                'next_step': 'retry',
                'confidence': 0.0
            }
    
    def _verify_voice_attempt(self, username: str, voice_data, attempt: dict, 
                             enable_fallback: bool, client_ip: str = None) -> Dict:
        """Verify voice authentication attempt"""
        try:
            attempt['voice_attempts'] += 1
            logger.info(f"[v0] Voice authentication attempt {attempt['voice_attempts']} for {username}")
            
            # Verify voice using voice verifier
            voice_result = self.voice_verifier.verify(username, voice_data)
            
            if voice_result.get('authenticated', False):
                # Voice authentication successful
                logger.info(f"[v0] Voice authentication successful for: {username}")
                if self.audit_logger:
                    self.audit_logger.log_security_event(
                        "VOICE_AUTH_SUCCESS", 
                        f"User: {username}, Confidence: {voice_result.get('confidence', 0)}"
                    )
                
                # Clear attempt tracking
                if username in self.auth_attempts:
                    del self.auth_attempts[username]
                
                return {
                    'authenticated': True,
                    'method': 'voice',
                    'reason': 'Voice authentication successful',
                    'fallback_available': False,
                    'next_step': 'success',
                    'confidence': voice_result.get('confidence', 0.0)
                }
            else:
                # Voice authentication failed
                logger.warning(f"[v0] Voice authentication failed for: {username}")
                if self.audit_logger:
                    self.audit_logger.log_security_event(
                        "VOICE_AUTH_FAILED",
                        f"User: {username}, Reason: {voice_result.get('reason', 'Unknown')}"
                    )
                
                # Check if fallback available
                if enable_fallback:
                    return {
                        'authenticated': False,
                        'method': 'voice',
                        'reason': voice_result.get('reason', 'Voice authentication failed'),
                        'fallback_available': True,
                        'next_step': 'pin',
                        'confidence': voice_result.get('confidence', 0.0),
                        'message': 'Voice authentication failed. You can use your PIN code as fallback.'
                    }
                else:
                    return {
                        'authenticated': False,
                        'method': 'voice',
                        'reason': 'Voice authentication failed. No fallback available.',
                        'fallback_available': False,
                        'next_step': 'retry',
                        'confidence': voice_result.get('confidence', 0.0)
                    }
        
        except Exception as e:
            logger.error(f"[v0] Voice verification error: {type(e).__name__}")
            if self.audit_logger:
                self.audit_logger.log_security_event("VOICE_VERIFY_ERROR", str(type(e).__name__))
            
            # On error, allow PIN fallback
            if enable_fallback:
                return {
                    'authenticated': False,
                    'method': 'voice_error',
                    'reason': 'Voice system error',
                    'fallback_available': True,
                    'next_step': 'pin',
                    'confidence': 0.0,
                    'message': 'Voice system temporarily unavailable. Please use your PIN code.'
                }
            else:
                return {
                    'authenticated': False,
                    'method': 'voice_error',
                    'reason': 'Voice system error',
                    'fallback_available': False,
                    'next_step': 'retry',
                    'confidence': 0.0
                }
    
    def _verify_pin_attempt(self, username: str, pin_code: str, attempt: dict, 
                           client_ip: str = None) -> Dict:
        """Verify PIN authentication attempt"""
        try:
            attempt['pin_attempts'] += 1
            logger.info(f"[v0] PIN authentication attempt {attempt['pin_attempts']} for {username}")
            
            # Verify PIN
            pin_result = self.pin_auth.verify_pin(username, pin_code, client_ip)
            
            if pin_result.get('authenticated', False):
                # PIN authentication successful
                logger.info(f"[v0] PIN authentication successful for: {username}")
                if self.audit_logger:
                    self.audit_logger.log_security_event("PIN_AUTH_SUCCESS", f"User: {username}")
                
                # Clear attempt tracking
                if username in self.auth_attempts:
                    del self.auth_attempts[username]
                
                return {
                    'authenticated': True,
                    'method': 'pin',
                    'reason': 'PIN authentication successful',
                    'fallback_available': False,
                    'next_step': 'success',
                    'confidence': 1.0
                }
            else:
                # PIN authentication failed
                logger.warning(f"[v0] PIN authentication failed for: {username}")
                if self.audit_logger:
                    self.audit_logger.log_security_event(
                        "PIN_AUTH_FAILED",
                        f"User: {username}, Locked: {pin_result.get('locked_out', False)}"
                    )
                
                if pin_result.get('locked_out', False):
                    # Account locked due to too many failed attempts
                    return {
                        'authenticated': False,
                        'method': 'pin',
                        'reason': pin_result.get('reason', 'Account locked'),
                        'fallback_available': False,
                        'next_step': 'locked',
                        'confidence': 0.0,
                        'locked_out': True,
                        'retry_after_minutes': pin_result.get('retry_after_minutes', 30),
                        'message': f'Account locked. Please try again in {pin_result.get("retry_after_minutes", 30)} minutes.'
                    }
                else:
                    # PIN incorrect
                    attempts_remaining = pin_result.get('attempts_remaining', 0)
                    return {
                        'authenticated': False,
                        'method': 'pin',
                        'reason': pin_result.get('reason', 'Invalid PIN'),
                        'fallback_available': True,
                        'next_step': 'pin',
                        'confidence': 0.0,
                        'attempts_remaining': attempts_remaining,
                        'message': pin_result.get('reason', 'Invalid PIN. Please try again.')
                    }
        
        except Exception as e:
            logger.error(f"[v0] PIN verification error: {type(e).__name__}")
            if self.audit_logger:
                self.audit_logger.log_security_event("PIN_VERIFY_ERROR", str(type(e).__name__))
            
            return {
                'authenticated': False,
                'method': 'pin_error',
                'reason': 'PIN verification failed',
                'fallback_available': False,
                'next_step': 'retry',
                'confidence': 0.0
            }
    
    def reset_for_user(self, username: str):
        """Reset authentication state for user"""
        if username in self.auth_attempts:
            del self.auth_attempts[username]
        logger.info(f"[v0] Authentication state reset for: {username}")
    
    def get_authentication_flow_status(self, username: str) -> Dict:
        """Get current authentication flow status"""
        if username in self.auth_attempts:
            attempt = self.auth_attempts[username]
            return {
                'in_progress': True,
                'voice_attempts': attempt['voice_attempts'],
                'pin_attempts': attempt['pin_attempts'],
                'started': attempt['started'].isoformat()
            }
        return {
            'in_progress': False,
            'voice_attempts': 0,
            'pin_attempts': 0,
            'started': None
        }
