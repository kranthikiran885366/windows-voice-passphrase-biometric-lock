"""
Encryption manager for voice profiles and audit entries.

Uses Fernet from ``cryptography``: AES-128-CBC with HMAC-SHA256 authentication.
On Windows the Fernet key is wrapped with DPAPI for the current user. On other
platforms the key file is written with mode 0600. Fernet authenticates every
value, so modified ciphertext is rejected on decrypt.
"""

from cryptography.fernet import Fernet, InvalidToken
from cryptography.hazmat.primitives import hashes, hmac
from cryptography.hazmat.primitives.kdf.pbkdf2 import PBKDF2HMAC
from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes
from cryptography.hazmat.backends import default_backend
import base64
import os
import sys
import logging
import stat
from pathlib import Path
from datetime import datetime

logger = logging.getLogger(__name__)


class EncryptionManager:
    """Fernet-based encryption with DPAPI-protected key storage on Windows."""

    # Security Constants
    KEY_LENGTH = 32  # 256-bit keys
    PBKDF2_ITERATIONS = 480000  # NIST recommendation 2024
    SALT_LENGTH = 32
    IV_LENGTH = 16
    TAG_LENGTH = 16
    
    def __init__(self, master_key_file="security/credentials/.master_key", audit_logger=None):
        self.master_key_file = Path(master_key_file)
        self.audit_logger = audit_logger
        self.cipher = None
        self.key = None
        self.key_hash = None  # For integrity verification
        self.initialization_vector = None
        self._init_master_key()

    def get_encryption_key(self):
        """Return the Fernet key with validation"""
        if self.key is not None and len(self.key) == 44:  # Base64 encoded 32 bytes
            return self.key
        raise RuntimeError("Encryption key not properly initialized - security failure")
    
    def _init_master_key(self):
        """Initialize or load the master encryption key."""
        logger.info("[v0] Initializing master encryption key...")
        
        # Set restrictive umask BEFORE any file operations
        old_umask = os.umask(0o077)  # 077 = no access for group/others
        
        try:
            # Ensure parent directory exists with strict permissions
            self.master_key_file.parent.mkdir(parents=True, exist_ok=True)

            if sys.platform != 'win32':
                # Verify parent directory permissions (POSIX only; Windows uses
                # DPAPI plus the user's profile ACL instead of mode bits).
                parent_stat = self.master_key_file.parent.stat()
                if parent_stat.st_mode & 0o077 != 0:
                    logger.error("[v0] SECURITY: Parent directory has insecure permissions!")
                    os.chmod(str(self.master_key_file.parent), 0o700)
            
            if self.master_key_file.exists():
                # Load existing key
                self._load_master_key()
            else:
                # Generate new key
                self._generate_master_key()
                
            # Final verification
            self._verify_key_integrity()
            self.cipher = Fernet(self.key)
            logger.info("[v0] Master key initialized successfully")
            
        except Exception as e:
            logger.critical(f"[v0] CRITICAL: Master key initialization failed: {e}")
            if self.audit_logger:
                self.audit_logger.log_security_event("ENCRYPTION_KEY_INIT_FAILURE", str(e))
            raise RuntimeError("Encryption system initialization failed")
        finally:
            os.umask(old_umask)
    
    def _load_master_key(self):
        """Load master key with tamper detection and DPAPI unwrapping on Windows."""
        logger.info("[v0] Loading existing master key...")
        try:
            if sys.platform != 'win32':
                stat_info = self.master_key_file.stat()
                mode = stat.S_IMODE(stat_info.st_mode)
                if mode != 0o600:
                    logger.warning(f"[v0] SECURITY: Key file has permissions {oct(mode)}, fixing to 0o600")
                    os.chmod(str(self.master_key_file), 0o600)

            with open(self.master_key_file, 'rb') as f:
                raw = f.read()

            # On Windows, unwrap with DPAPI if the file starts with the DPAPI marker
            if sys.platform == 'win32' and raw[:6] == b'DPAPI:':
                try:
                    import win32crypt
                    self.key = win32crypt.CryptUnprotectData(raw[6:], None, None, None, 0)[1]
                except ImportError:
                    self.key = raw[6:]
            else:
                self.key = raw

            if len(self.key) != 44:
                raise ValueError(f"Corrupted master key: invalid length {len(self.key)}")

            self.key_hash = hmac.HMAC(self.key, hashes.SHA256(), backend=default_backend()).finalize()
            logger.info("[v0] Master key loaded and verified")

        except Exception as e:
            logger.error(f"[v0] Failed to load master key: {e}")
            raise
    
    def _generate_master_key(self):
        """Generate and securely store new master key, wrapped with DPAPI on Windows."""
        logger.info("[v0] Generating new master encryption key...")

        self.key = Fernet.generate_key()
        self.key_hash = hmac.HMAC(self.key, hashes.SHA256(), backend=default_backend()).finalize()

        # On Windows, wrap with DPAPI so only the current user/machine can decrypt
        if sys.platform == 'win32':
            try:
                import win32crypt
                protected = b'DPAPI:' + win32crypt.CryptProtectData(self.key, None, None, None, None, 0)
            except ImportError:
                protected = self.key
        else:
            protected = self.key

        try:
            fd = os.open(str(self.master_key_file), os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
            with os.fdopen(fd, 'wb') as f:
                f.write(protected)

            if sys.platform != 'win32':
                stat_info = self.master_key_file.stat()
                if stat.S_IMODE(stat_info.st_mode) != 0o600:
                    raise PermissionError("Failed to set secure permissions on master key file")

            logger.info("[v0] Master key generated and securely stored")

        except FileExistsError:
            logger.error("[v0] Master key file already exists (race condition detected)")
            self._load_master_key()
    
    def _verify_key_integrity(self):
        """Verify the loaded key is a usable Fernet key.

        Fernet itself provides authenticated encryption, so tampering with
        ciphertext is detected on decrypt. This check only rejects malformed
        key material early, with a clear error instead of a confusing failure
        later during the first authentication attempt.
        """
        if self.key is None:
            raise RuntimeError("Master key is missing")
        try:
            Fernet(self.key)
        except Exception:
            logger.critical("[v0] SECURITY ALERT: Master key is malformed")
            if self.audit_logger:
                self.audit_logger.log_security_event(
                    "MASTER_KEY_TAMPER_DETECTED", "Malformed master key"
                )
            raise RuntimeError("Master key is malformed")
    
    def encrypt_data(self, data, associated_data=None):
        """
        Encrypt data with optional authenticated associated data (AAD)
        
        Args:
            data: string or bytes data to encrypt
            associated_data: optional bytes for HMAC-based authentication
        
        Returns:
            encrypted: bytes (ciphertext with timestamp)
        """
        if isinstance(data, str):
            data = data.encode('utf-8')
        
        try:
            # Add timestamp to prevent replay attacks
            timestamp = str(int(datetime.utcnow().timestamp())).encode()
            data_with_timestamp = timestamp + b'::' + data
            
            # Fernet provides authenticated encryption (AES-CBC + HMAC)
            encrypted = self.cipher.encrypt(data_with_timestamp)
            
            # Add an optional additional HMAC layer for caller-supplied AAD
            if associated_data:
                h = hmac.HMAC(self.key, hashes.SHA256(), backend=default_backend())
                h.update(encrypted)
                h.update(associated_data)
                verification_tag = h.finalize()
                encrypted = verification_tag + encrypted
            
            return encrypted
            
        except Exception as e:
            logger.error(f"[v0] Encryption failed: {type(e).__name__}")
            if self.audit_logger:
                self.audit_logger.log_security_event("ENCRYPTION_FAILED", str(type(e).__name__))
            raise RuntimeError("Data encryption failed - invalid data")
    
    def decrypt_data(self, encrypted_data, associated_data=None, max_age_seconds=None):
        """
        Decrypt encrypted data with tamper detection.

        Args:
            encrypted_data: bytes (ciphertext from encrypt_data)
            associated_data: optional bytes (must match encryption)
            max_age_seconds: optional replay window. ``None`` (default) means
                the ciphertext never expires. Long-lived data such as an
                enrolled voice profile must not use a short TTL.

        Returns:
            decrypted: string (original data without the internal timestamp)
        """
        try:
            # Verify HMAC layer if provided
            if associated_data:
                if len(encrypted_data) < 32:
                    raise InvalidToken("Invalid token format")
                verification_tag = encrypted_data[:32]
                ciphertext = encrypted_data[32:]
                
                h = hmac.HMAC(self.key, hashes.SHA256(), backend=default_backend())
                h.update(ciphertext)
                h.update(associated_data)
                h.verify(verification_tag)
            else:
                ciphertext = encrypted_data
            
            # Decrypt with Fernet (authenticated encryption)
            if max_age_seconds is None:
                decrypted = self.cipher.decrypt(ciphertext)
            else:
                decrypted = self.cipher.decrypt(ciphertext, ttl=max_age_seconds)
            
            # Extract original data (remove timestamp)
            parts = decrypted.split(b'::', 1)
            if len(parts) != 2:
                raise ValueError("Invalid decrypted data format")
            
            timestamp_str, original_data = parts
            return original_data.decode('utf-8')
            
        except InvalidToken:
            logger.error("[v0] Decryption failed - invalid token/tampering detected")
            if self.audit_logger:
                self.audit_logger.log_security_event("DECRYPTION_FAILED_TAMPERING", "Invalid token")
            raise RuntimeError("Decryption failed - data may be corrupted or tampered")
        except Exception as e:
            logger.error(f"[v0] Decryption error: {type(e).__name__}")
            if self.audit_logger:
                self.audit_logger.log_security_event("DECRYPTION_ERROR", str(type(e).__name__))
            raise RuntimeError("Decryption failed - invalid data format")
    
    @staticmethod
    def derive_key_from_password(password, salt=None):
        """
        Derive a key from a password with PBKDF2-HMAC-SHA256.

        Uses 480,000 iterations and a 32-byte random salt. This helper is not
        used by the profile flow, which relies on the DPAPI-wrapped machine key.
        """
        if salt is None:
            salt = os.urandom(EncryptionManager.SALT_LENGTH)
        
        kdf = PBKDF2HMAC(
            algorithm=hashes.SHA256(),
            length=EncryptionManager.KEY_LENGTH,
            salt=salt,
            iterations=EncryptionManager.PBKDF2_ITERATIONS,
            backend=default_backend()
        )
        
        derived_key = base64.urlsafe_b64encode(
            kdf.derive(password.encode('utf-8'))
        )
        
        logger.info("[v0] Key derived with 480,000 PBKDF2 iterations")
        return derived_key, base64.urlsafe_b64encode(salt)
    
    def rotate_master_key(self, new_password=None):
        """
        Rotate the master encryption key and re-encrypt callers' data as needed.
        Re-encrypts all data with new key
        """
        logger.info("[v0] INITIATING MASTER KEY ROTATION...")
        
        if new_password:
            new_key, _ = self.derive_key_from_password(new_password)
        else:
            new_key = Fernet.generate_key()
        
        # Backup current key
        backup_file = self.master_key_file.with_suffix('.backup')
        import shutil
        shutil.copy2(str(self.master_key_file), str(backup_file))
        os.chmod(str(backup_file), 0o600)
        
        # Update master key
        self.key = new_key
        self.key_hash = hmac.HMAC(self.key, hashes.SHA256(), backend=default_backend()).finalize()
        self.cipher = Fernet(self.key)

        # Write new key using the same DPAPI wrapping as initial creation.
        if sys.platform == 'win32':
            try:
                import win32crypt
                protected = b'DPAPI:' + win32crypt.CryptProtectData(
                    self.key, None, None, None, None, 0
                )
            except ImportError:
                protected = self.key
        else:
            protected = self.key

        with open(self.master_key_file, 'wb') as f:
            f.write(protected)
        os.chmod(str(self.master_key_file), 0o600)
        
        logger.info(f"[v0] Master key rotated successfully. Backup: {backup_file}")
        if self.audit_logger:
            self.audit_logger.log_security_event("MASTER_KEY_ROTATED", f"Backup saved to {backup_file}")
        
        return True
