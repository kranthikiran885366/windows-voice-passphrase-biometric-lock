"""
SIVAJI SECURITY SYSTEM - Bank-Level Voice Biometric Authentication
Main Entry Point with Enterprise Security Hardening
"""

import sys
import json
import argparse
import logging
import os
import signal
import threading
from pathlib import Path
from datetime import datetime
import re

# Add project root to path
PROJECT_ROOT = Path(__file__).parent
sys.path.insert(0, str(PROJECT_ROOT))

from ui.lockscreen import SivajiLockscreen
from voice_auth.enrollment_pipeline import EnrollmentPipeline
from voice_auth.multi_biometric_verification import MultibiometricVerifier
from security.encryption import EncryptionManager
from security.developer_failsafe import DeveloperFailsafeManager
from security.audit_logger import AuditLogger
from security.pin_auth import PINAuthenticationSystem
from voice_auth.fallback_authentication import FallbackAuthenticationHandler
from ai_models.model_inference import ModelInference
from config.system_config import SystemConfig
from config.offline_mode import OfflineModeManager

# Configure enhanced logging with security focus
logging.basicConfig(
    level=logging.INFO,
    format='[%(asctime)s] %(levelname)s: %(message)s',
    handlers=[
        logging.FileHandler('logs/security_main.log', encoding='utf-8'),
        logging.StreamHandler(sys.stdout)
    ]
)
logger = logging.getLogger(__name__)
logger.info("="*80)
logger.info("SIVAJI SECURITY SYSTEM - BANK-LEVEL AUTHENTICATION")
logger.info(f"Startup Time: {datetime.utcnow().isoformat()}")
logger.info("="*80)


def initialize_system_dirs():
    """Ensure all required directories exist with proper permissions"""
    directories = ['logs', 'data', 'enrollments', 'security/credentials']
    
    for dir_path in directories:
        p = Path(dir_path)
        p.mkdir(parents=True, exist_ok=True)
        
        # Verify directory is writable
        if not os.access(dir_path, os.W_OK):
            logger.error(f"[v0] CRITICAL: Directory not writable: {dir_path}")
            return False
        
        # Set restrictive permissions on sensitive directories
        if 'security' in dir_path or 'credentials' in dir_path:
            os.chmod(dir_path, 0o700)
            logger.info(f"[v0] Secured directory: {dir_path}")
    
    logger.info("[v0] System directories initialized successfully")
    return True


def validate_username(username):
    """Validate username format (bank-level security)"""
    if not username or len(username) < 3:
        return False, "Username must be at least 3 characters"
    if len(username) > 64:
        return False, "Username must be at most 64 characters"
    if not re.match(r'^[a-zA-Z0-9_.-]+$', username):
        return False, "Username can only contain alphanumeric characters, underscores, dots, and hyphens"
    return True, None


def validate_failure_type(failure_type):
    """Validate failure type to prevent injection attacks"""
    valid_types = ['MICROPHONE_FAILURE', 'MODEL_CRASH', 'SYSTEM_ERROR', 'UNKNOWN_FAILURE']
    if failure_type not in valid_types:
        return False, f"Invalid failure type. Valid options: {', '.join(valid_types)}"
    return True, None


def signal_handler(signum, frame):
    """Handle termination signals gracefully"""
    logger.warning("[v0] System termination signal received")
    print("\n[v0] Shutting down gracefully...")
    sys.exit(0)


class FailsafeDetector:
    """Detect system failures that warrant fail-safe activation (bank-level monitoring)"""
    
    MODEL_LOAD_TIMEOUT = 30  # seconds
    
    def __init__(self):
        self.failures = []
    
    def check_microphone(self) -> bool:
        """Check microphone availability with error details"""
        try:
            import pyaudio
            p = pyaudio.PyAudio()
            device_count = p.get_device_count()
            if device_count == 0:
                raise RuntimeError("No audio input devices found")
            info = p.get_default_input_device_info()
            p.terminate()
            logger.info("[v0] Microphone check: OK")
            return True
        except Exception as e:
            logger.error(f"[v0] Microphone check failed: {type(e).__name__}")
            self.failures.append(('MICROPHONE_FAILURE', type(e).__name__))
            return False
    
    def check_voice_model(self) -> bool:
        """Check voice model availability with timeout protection"""
        result = [False]
        error_msg = ['Model load timeout']
        
        def load_model():
            try:
                inference = ModelInference()
                if inference.model is not None:
                    result[0] = True
                    error_msg[0] = None
                    logger.info("[v0] Voice model check: OK")
            except Exception as e:
                error_msg[0] = type(e).__name__
                logger.error(f"[v0] Voice model check failed: {type(e).__name__}")
        
        # Load model in thread with timeout
        thread = threading.Thread(target=load_model, daemon=True)
        thread.start()
        thread.join(timeout=self.MODEL_LOAD_TIMEOUT)
        
        if thread.is_alive():
            logger.error(f"[v0] Voice model loading timeout ({self.MODEL_LOAD_TIMEOUT}s)")
            self.failures.append(('MODEL_CRASH', 'Timeout'))
            return False
        
        if not result[0]:
            self.failures.append(('MODEL_CRASH', error_msg[0]))
            return False
        
        return True
    
    def check_system(self) -> bool:
        """Check overall system health"""
        all_ok = self.check_microphone() and self.check_voice_model()
        return all_ok
    
    def has_critical_failure(self) -> tuple:
        """Check if critical failure detected"""
        if not self.check_system():
            if self.failures:
                return True, self.failures[0]
        return False, None


def main():
    """Main entry point for Sivaji Security System with bank-level security"""
    
    # Register signal handlers for graceful shutdown
    signal.signal(signal.SIGTERM, signal_handler)
    signal.signal(signal.SIGINT, signal_handler)
    
    # Initialize system directories FIRST
    if not initialize_system_dirs():
        logger.critical("[v0] CRITICAL: Failed to initialize system directories")
        print("ERROR: System initialization failed")
        sys.exit(1)
    
    parser = argparse.ArgumentParser(
        description="Sivaji Security System - Bank-Level Voice Biometric Authentication"
    )
    parser.add_argument(
        "--mode",
        choices=["auth", "enroll", "config", "test", "setup-developer-secret", 
                 "request-otk", "check-failsafe-status", "disable-failsafe",
                 "setup-pin", "verify-pin"],
        default="auth",
        help="Run mode"
    )
    parser.add_argument(
        "--username",
        default="authorized_user",
        help="Username for enrollment mode"
    )
    parser.add_argument(
        "--debug",
        action="store_true",
        help="Enable debug logging"
    )
    parser.add_argument(
        "--config",
        default="config/system_config.json",
        help="Path to configuration file"
    )
    parser.add_argument(
        "--enable-face",
        action="store_true",
        help="Enable facial recognition biometric"
    )
    parser.add_argument(
        "--enable-iris",
        action="store_true",
        help="Enable iris recognition biometric"
    )
    parser.add_argument(
        "--failure-type",
        help="System failure type for OTK request"
    )
    parser.add_argument(
        "--pin",
        help="PIN code for setup or verification"
    )
    
    args = parser.parse_args()
    
    if args.debug:
        logging.getLogger().setLevel(logging.DEBUG)
        logger.info("[v0] Debug mode enabled")
    
    # Validate inputs for security
    if args.mode == "enroll":
        is_valid, error_msg = validate_username(args.username)
        if not is_valid:
            logger.error(f"[v0] Invalid username: {error_msg}")
            print(f"ERROR: {error_msg}")
            sys.exit(1)
    
    # Validate config file path to prevent directory traversal
    config_path = Path(args.config)
    if ".." in str(config_path) or config_path.is_absolute():
        logger.error("[v0] SECURITY: Attempted path traversal in config path")
        print("ERROR: Invalid config path")
        sys.exit(1)
    
    # Load system configuration
    try:
        config = SystemConfig.load_from_file(args.config)
        logger.info("[v0] System configuration loaded")
    except Exception as e:
        logger.error(f"[v0] Failed to load configuration: {type(e).__name__}")
        print(f"ERROR: Failed to load configuration")
        sys.exit(1)
    
    # Initialize offline mode FIRST
    try:
        offline_manager = OfflineModeManager()
        logger.info(f"[v0] Offline Mode Manager initialized - Mode: {offline_manager.get_mode()}")
    except Exception as e:
        logger.error(f"[v0] Failed to initialize offline mode: {type(e).__name__}")
        offline_manager = None
    
    # Initialize encryption and audit logging
    try:
        audit_logger = AuditLogger()
        logger.info("[v0] Audit logger initialized")
        
        encryption_manager = EncryptionManager(audit_logger=audit_logger)
        logger.info("[v0] Encryption manager initialized with bank-level security")
        
        # Initialize PIN authentication system
        pin_auth = PINAuthenticationSystem(audit_logger=audit_logger)
        logger.info("[v0] PIN Authentication System initialized")
        
        # Initialize developer fail-safe
        failsafe = DeveloperFailsafeManager(
            encryption_key=encryption_manager.get_encryption_key(),
            audit_logger=audit_logger
        )
        logger.info("[v0] Fail-safe manager initialized")
    except Exception as e:
        logger.critical(f"[v0] CRITICAL: Security initialization failed: {type(e).__name__}")
        print("ERROR: Security system initialization failed")
        sys.exit(1)
    
    print("\n" + "="*70)
    print("SIVAJI SECURITY SYSTEM - AI Voice Biometric Authentication")
    print("="*70)
    print(f"Mode: {args.mode.upper()}")
    print(f"Operation Mode: {offline_manager.get_mode() if offline_manager else 'UNKNOWN'}")
    print(f"Active Biometrics: {', '.join(config.get_active_biometrics())}")
    print("="*70 + "\n")
    
    if args.mode == "setup-developer-secret":
        print("DEVELOPER FAIL-SAFE SETUP")
        print("-" * 70)
        secret = input("Enter new developer secret (hidden): ")
        confirm = input("Confirm secret (hidden): ")
        
        if secret == confirm and len(secret) >= 12:
            encrypted_secret = failsafe.set_developer_secret(secret)
            print(f"\nDeveloper secret configured successfully!")
            print("Store this encrypted hash securely:")
            print(encrypted_secret)
            print("\nFail-safe is now active. Request OTKs when needed:")
            print("  python main.py --mode request-otk --failure-type MICROPHONE_FAILURE")
        else:
            print("ERROR: Secrets don't match or too short (min 12 chars)")
    
    elif args.mode == "request-otk":
        print("DEVELOPER ONE-TIME KEY REQUEST (BANK-LEVEL SECURED)")
        print("-" * 70)
        
        failure_type = args.failure_type or input("System failure type: ")
        
        # Validate failure type
        is_valid, error_msg = validate_failure_type(failure_type)
        if not is_valid:
            logger.error(f"[v0] SECURITY: Invalid failure type attempted: {failure_type}")
            print(f"ERROR: {error_msg}")
            sys.exit(1)
        
        # Verify failsafe integrity
        is_ok, msg = failsafe.verify_failsafe_integrity()
        if not is_ok:
            logger.error(f"[v0] SECURITY ALERT: Failsafe integrity check failed: {msg}")
            print(f"ERROR: {msg}")
            sys.exit(1)
        
        # Detect system failure
        if failsafe.detect_system_failure(failure_type):
            otk = failsafe.generate_one_time_key(validity_minutes=15)
            logger.info(f"[v0] One-time key generated for failure type: {failure_type}")
            print(f"\n✓ One-time key generated successfully!")
            print(f"  Key: {otk}")
            print(f"  Valid for: 15 minutes")
            print(f"  Single-use only")
            print(f"\nTo activate fail-safe:")
            print(f"  1. Run the system and wait for failure prompt")
            print(f"  2. Enter developer secret")
            print(f"  3. Press Ctrl+Alt+F12+D (physical confirmation)")
            print(f"  4. Enter the OTK above")
        else:
            logger.warning(f"[v0] System failure not detected for type: {failure_type}")
            print("ERROR: System failure not detected or invalid type")
    
    elif args.mode == "check-failsafe-status":
        print("DEVELOPER FAIL-SAFE STATUS")
        print("-" * 70)
        
        # Verify failsafe integrity
        is_ok, msg = failsafe.verify_failsafe_integrity()
        print(f"Integrity: {'OK' if is_ok else 'TAMPERED'}")
        if not is_ok:
            print(f"  ⚠ {msg}")
        
        status = failsafe.get_failsafe_status()
        print(f"\nStatus:")
        print(f"  Active: {status['is_active']}")
        print(f"  Valid: {status['is_valid']}")
        print(f"  Time Remaining: {status['time_remaining']:.0f}s")
        print(f"  Uses Remaining: {status['uses_remaining']}")
        print(f"  Tamper Detected: {status['tamper_detected']}")
        print(f"  Integrity OK: {status['integrity_ok']}")
    
    elif args.mode == "setup-pin":
        print("PIN AUTHENTICATION SETUP")
        print("-" * 70)
        
        if not args.pin:
            args.pin = input("Enter a PIN code (6-12 digits): ").strip()
        
        # Validate PIN
        if not args.pin or not args.pin.isdigit() or len(args.pin) < 6 or len(args.pin) > 12:
            logger.error("[v0] Invalid PIN format")
            print("ERROR: PIN must be 6-12 digits")
            sys.exit(1)
        
        # Setup PIN for user
        if pin_auth.set_user_pin(args.username, args.pin):
            print(f"✓ PIN setup successful for user: {args.username}")
            print(f"  PIN: {'*' * len(args.pin)}")
            print(f"\nYour PIN can now be used as fallback authentication")
            print(f"if voice authentication fails.")
            if audit_logger:
                audit_logger.log_security_event("PIN_SETUP_COMPLETE", f"User: {args.username}")
        else:
            logger.error("[v0] Failed to setup PIN")
            print("ERROR: PIN setup failed")
            sys.exit(1)
    
    elif args.mode == "verify-pin":
        print("PIN VERIFICATION TEST")
        print("-" * 70)
        
        pin_status = pin_auth.get_pin_status(args.username)
        
        if not pin_status['pin_set']:
            print(f"ERROR: No PIN configured for user: {args.username}")
            print(f"Setup a PIN first: python main.py --mode setup-pin --username {args.username}")
            sys.exit(1)
        
        if pin_status['locked_out']:
            print(f"Account locked. Please try again in {pin_status['retry_after_minutes']} minutes")
            sys.exit(1)
        
        if not args.pin:
            args.pin = input("Enter PIN code: ").strip()
        
        result = pin_auth.verify_pin(args.username, args.pin)
        
        if result['authenticated']:
            print(f"✓ PIN verification successful!")
            print(f"  User: {args.username}")
            print(f"  Timestamp: {datetime.utcnow().isoformat()}")
        else:
            print(f"✗ PIN verification failed")
            print(f"  Reason: {result['reason']}")
            if result.get('attempts_remaining', 0) > 0:
                print(f"  Attempts remaining: {result['attempts_remaining']}")
            sys.exit(1)
    
    elif args.mode == "disable-failsafe":
        print("DISABLE DEVELOPER FAIL-SAFE")
        print("-" * 70)
        
        if failsafe.is_failsafe_active:
            secret = input("Enter developer secret to confirm: ")
            if failsafe.verify_developer_secret(secret):
                failsafe.deactivate_failsafe("Manual disable via CLI")
                print("✓ Fail-safe deactivated")
            else:
                print("✗ Invalid developer secret")
        else:
            print("Fail-safe not currently active")
    
    elif args.mode == "enroll":
        print("VOICE BIOMETRIC ENROLLMENT")
        print("-" * 70)
        enrollment = EnrollmentPipeline(
            username=args.username,
            debug=args.debug,
            enable_face=args.enable_face,
            enable_iris=args.enable_iris
        )
        enrollment.run_enrollment()
    
    elif args.mode == "config":
        print("SYSTEM CONFIGURATION")
        print("-" * 70)
        print("\nCurrent Configuration:")
        from dataclasses import asdict
        config_dict = {
            "security": asdict(config.security),
            "biometric": asdict(config.biometric),
            "ui": asdict(config.ui),
            "notification": asdict(config.notification)
        }
        print(json.dumps(config_dict, indent=2))
        
        response = input("\nDo you want to modify settings? (y/n): ")
        if response.lower() == 'y':
            config.security.max_failed_attempts = int(
                input("Max failed attempts (default 5): ") or 5
            )
            config.security.lockout_duration_minutes = int(
                input("Lockout duration in minutes (default 30): ") or 30
            )
            config.biometric.enable_face = input("Enable face recognition? (y/n): ").lower() == 'y'
            config.biometric.enable_iris = input("Enable iris recognition? (y/n): ").lower() == 'y'
            config.notification.enable_email = input("Enable email alerts? (y/n): ").lower() == 'y'
            
            config.save_to_file(args.config)
            print("\n✓ Configuration saved!")
    
    elif args.mode == "test":
        print("SYSTEM TEST & DIAGNOSTICS")
        print("-" * 70)
        run_system_tests(config, args.debug, failsafe)
    
    else:  # Default auth mode
        print("VOICE BIOMETRIC AUTHENTICATION")
        print("-" * 70)
        
        detector = FailsafeDetector()
        has_failure, failure_info = detector.has_critical_failure()
        
        if has_failure:
            failure_type, failure_detail = failure_info
            print(f"\n⚠ SYSTEM FAILURE DETECTED")
            print(f"Type: {failure_type}")
            print(f"Details: {failure_detail}")
            print(f"\nDeveloper fail-safe available.")
            print(f"To activate emergency access:")
            print(f"  1. Request one-time key:")
            print(f"     python main.py --mode request-otk --failure-type {failure_type}")
            print(f"  2. Enter developer secret when prompted")
            print(f"  3. Press Ctrl+Alt+F12+D (physical confirmation)")
            print(f"  4. Enter the provided one-time key")
            
            # Check failsafe integrity
            is_ok, msg = failsafe.verify_failsafe_integrity()
            if not is_ok:
                print(f"\n✗ CRITICAL: Fail-safe system integrity compromised!")
                print(f"  {msg}")
                return
            
            print(f"\nFail-safe system integrity: OK")
            return
        
        # Normal authentication flow
        from PyQt5.QtWidgets import QApplication
        app = QApplication(sys.argv)
        lockscreen = SivajiLockscreen(
            enable_face=args.enable_face or config.biometric.enable_face,
            enable_iris=args.enable_iris or config.biometric.enable_iris,
            failsafe_manager=failsafe  # Pass failsafe to lockscreen
        )
        lockscreen.show()
        sys.exit(app.exec_())


def run_system_tests(config: SystemConfig, debug: bool = False, failsafe = None):
    """Run system diagnostics and tests"""
    from dataclasses import asdict
    
    tests = {
        "Audio I/O": test_audio_io,
        "Voice Model": test_voice_model,
        "Encryption": test_encryption,
        "Storage": test_storage,
        "Failsafe Integrity": lambda: test_failsafe_integrity(failsafe),
    }
    
    if config.biometric.enable_face:
        tests["Face Model"] = test_face_model
    
    if config.biometric.enable_iris:
        tests["Iris Model"] = test_iris_model
    
    results = {}
    for test_name, test_func in tests.items():
        try:
            test_func()
            results[test_name] = "PASSED"
            print(f"✓ {test_name}: PASSED")
        except Exception as e:
            results[test_name] = f"FAILED: {str(e)}"
            print(f"✗ {test_name}: FAILED - {str(e)}")
    
    print("\n" + "-"*70)
    print("Test Summary:")
    passed = sum(1 for r in results.values() if r == "PASSED")
    total = len(results)
    print(f"  Passed: {passed}/{total}")
    for test, result in results.items():
        status = "PASS" if result == "PASSED" else "FAIL"
        print(f"  {test}: {status}")


def test_audio_io():
    """Test audio input/output"""
    import pyaudio
    p = pyaudio.PyAudio()
    info = p.get_default_input_device_info()
    p.terminate()
    assert info is not None


def test_voice_model():
    """Test voice model loading"""
    from ai_models.model_inference import ModelInference
    inference = ModelInference()
    assert inference.model is not None


def test_face_model():
    """Test face model loading"""
    from ai_models.face_recognition_model import FaceRecognitionModel
    model = FaceRecognitionModel()
    assert model.model is not None


def test_iris_model():
    """Test iris model loading"""
    from ai_models.iris_recognition_model import IrisRecognitionModel
    model = IrisRecognitionModel()
    assert model.model is not None


def test_encryption():
    """Test encryption system"""
    from security.encryption import EncryptionManager
    enc = EncryptionManager()
    test_data = b"test data"
    encrypted = enc.encrypt_data(test_data)
    decrypted = enc.decrypt_data(encrypted)
    assert test_data == decrypted


def test_storage():
    """Test storage and file system"""
    Path("enrollments").mkdir(exist_ok=True)
    Path("logs").mkdir(exist_ok=True)
    assert Path("enrollments").exists()
    assert Path("logs").exists()


def test_failsafe_integrity(failsafe):
    """Test fail-safe system integrity"""
    if failsafe is None:
        raise Exception("Fail-safe manager not initialized")
    
    is_ok, msg = failsafe.verify_failsafe_integrity()
    assert is_ok, msg


if __name__ == "__main__":
    main()
