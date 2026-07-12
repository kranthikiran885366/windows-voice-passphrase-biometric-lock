"""
SIVAJI SECURITY SYSTEM - Windows Setup Wizard
Complete user onboarding with voice enrollment and PIN setup
Background model training and system initialization
"""

import sys
import os
from pathlib import Path
import logging
import time
import threading
from datetime import datetime

# Add project root to path
PROJECT_ROOT = Path(__file__).parent.parent
sys.path.insert(0, str(PROJECT_ROOT))

from voice_auth.enrollment_pipeline import EnrollmentPipeline
from security.encryption import EncryptionManager
from security.pin_auth import PINAuthenticationSystem
from security.audit_logger import AuditLogger
from config.system_config import SystemConfig
from ai_models.model_inference import ModelInference

# Configure logging
logging.basicConfig(
    level=logging.INFO,
    format='[%(asctime)s] %(levelname)s: %(message)s',
    handlers=[
        logging.FileHandler('logs/setup_wizard.log', encoding='utf-8'),
        logging.StreamHandler(sys.stdout)
    ]
)
logger = logging.getLogger(__name__)


class SetupWizard:
    """Interactive Windows setup wizard for SIVAJI"""
    
    def __init__(self):
        self.username = None
        self.full_name = None
        self.pin_code = None
        self.audit_logger = None
        self.encryption_manager = None
        self.pin_auth = None
        self.enrollment_pipeline = None
        self.setup_complete = False
        
    def show_welcome(self):
        """Display welcome screen"""
        self.clear_screen()
        print("╔" + "="*70 + "╗")
        print("║" + " "*70 + "║")
        print("║" + "  SIVAJI SECURITY SYSTEM - SETUP WIZARD".center(70) + "║")
        print("║" + "  Enterprise Voice Biometric Authentication".center(70) + "║")
        print("║" + " "*70 + "║")
        print("╚" + "="*70 + "╝")
        print()
        print("Welcome to SIVAJI Security System Setup!")
        print("This wizard will guide you through:")
        print("  1. User profile creation (name & username)")
        print("  2. Voice biometric enrollment (5 samples)")
        print("  3. PIN code setup (fallback authentication)")
        print("  4. System initialization")
        print()
        input("Press ENTER to continue...")
    
    def get_user_credentials(self):
        """Get user name and username"""
        self.clear_screen()
        print("STEP 1: USER PROFILE")
        print("="*70)
        print()
        
        while not self.full_name:
            self.full_name = input("Enter your full name: ").strip()
            if not self.full_name or len(self.full_name) < 2:
                print("ERROR: Name must be at least 2 characters")
                self.full_name = None
                continue
        
        while not self.username:
            self.username = input("Enter username (letters, numbers, underscore): ").strip()
            if not self.username or len(self.username) < 3:
                print("ERROR: Username must be at least 3 characters")
                self.username = None
                continue
            if not self.username.replace('_', '').replace('-', '').isalnum():
                print("ERROR: Username can only contain letters, numbers, underscore, hyphen")
                self.username = None
                continue
        
        print()
        print(f"✓ User Profile:")
        print(f"  Full Name: {self.full_name}")
        print(f"  Username: {self.username}")
        print()
        input("Press ENTER to continue...")
    
    def setup_voice_enrollment(self):
        """Guide voice enrollment process"""
        self.clear_screen()
        print("STEP 2: VOICE BIOMETRIC ENROLLMENT")
        print("="*70)
        print()
        print("You will record 5 voice samples to create your speaker profile.")
        print()
        print("Instructions:")
        print("  • Speak naturally in a quiet environment")
        print("  • Speak the given sentences clearly")
        print("  • Each sample should be ~10 seconds")
        print("  • Total enrollment time: ~2 minutes")
        print()
        print("Please ensure:")
        print("  ✓ Microphone is working and positioned correctly")
        print("  ✓ You are in a quiet environment")
        print("  ✓ You have ~5 minutes available")
        print()
        
        response = input("Ready to begin voice enrollment? (yes/no): ").strip().lower()
        if response != 'yes':
            print("Voice enrollment skipped. You can setup voice later.")
            return False
        
        # Initialize enrollment
        try:
            self.enrollment_pipeline = EnrollmentPipeline(
                username=self.username,
                audit_logger=self.audit_logger
            )
            
            print()
            print("Starting voice enrollment...")
            print("(This may take a moment to initialize models)")
            print()
            
            # Perform enrollment
            enrollment_result = self.enrollment_pipeline.enroll_user(
                audio_duration=30,  # 30 seconds per sample
                num_samples=5
            )
            
            if enrollment_result['success']:
                print()
                print("✓ Voice enrollment successful!")
                print(f"  Confidence Score: {enrollment_result.get('confidence', 'N/A')}")
                print(f"  Samples Recorded: 5")
                return True
            else:
                print()
                print("✗ Voice enrollment failed")
                print(f"  Reason: {enrollment_result.get('error', 'Unknown')}")
                return False
                
        except Exception as e:
            logger.error(f"Voice enrollment error: {e}")
            print(f"ERROR: {e}")
            return False
    
    def setup_pin_code(self):
        """Setup PIN fallback authentication"""
        self.clear_screen()
        print("STEP 3: PIN CODE SETUP (FALLBACK)")
        print("="*70)
        print()
        print("Setup a PIN code as fallback authentication method.")
        print("If voice recognition fails, you can unlock with this PIN.")
        print()
        print("PIN Requirements:")
        print("  • 6-12 digits (numbers only)")
        print("  • Easy to remember")
        print("  • Don't use obvious sequences (111111, 123456, etc.)")
        print()
        
        while not self.pin_code:
            pin = input("Enter PIN code (6-12 digits): ").strip()
            
            if not pin.isdigit():
                print("ERROR: PIN must contain only digits")
                continue
            
            if len(pin) < 6 or len(pin) > 12:
                print("ERROR: PIN must be 6-12 digits long")
                continue
            
            if pin in ['111111', '222222', '333333', '000000', '123456', '654321']:
                response = input("This is a common/weak PIN. Use anyway? (yes/no): ")
                if response.lower() != 'yes':
                    continue
            
            # Confirm PIN
            confirm_pin = input("Confirm PIN code: ").strip()
            if pin != confirm_pin:
                print("ERROR: PINs do not match")
                continue
            
            self.pin_code = pin
        
        # Setup PIN in system
        try:
            if self.pin_auth.set_user_pin(self.username, self.pin_code):
                print()
                print("✓ PIN code setup successful!")
                print(f"  PIN: {'*' * len(self.pin_code)}")
                return True
            else:
                print("ERROR: Failed to setup PIN")
                return False
        except Exception as e:
            logger.error(f"PIN setup error: {e}")
            print(f"ERROR: {e}")
            return False
    
    def initialize_system(self):
        """Initialize system components"""
        self.clear_screen()
        print("STEP 4: SYSTEM INITIALIZATION")
        print("="*70)
        print()
        
        try:
            # Initialize audit logger
            print("[1/4] Initializing audit logger...", end=" ", flush=True)
            self.audit_logger = AuditLogger()
            print("✓")
            
            # Initialize encryption
            print("[2/4] Initializing encryption...", end=" ", flush=True)
            self.encryption_manager = EncryptionManager(audit_logger=self.audit_logger)
            print("✓")
            
            # Initialize PIN auth
            print("[3/4] Initializing PIN authentication...", end=" ", flush=True)
            self.pin_auth = PINAuthenticationSystem(audit_logger=self.audit_logger)
            print("✓")
            
            # Create directories
            print("[4/4] Creating system directories...", end=" ", flush=True)
            dirs = ['logs', 'data', 'enrollments', 'security/credentials', 'data/cache/voice_features']
            for d in dirs:
                Path(d).mkdir(parents=True, exist_ok=True)
            print("✓")
            
            print()
            print("✓ System initialized successfully!")
            return True
            
        except Exception as e:
            logger.error(f"System initialization error: {e}")
            print(f"\nERROR: {e}")
            return False
    
    def train_models_background(self):
        """Train/optimize models in background"""
        self.clear_screen()
        print("STEP 5: BACKGROUND TRAINING")
        print("="*70)
        print()
        print("Optimizing AI models for your system...")
        print("This may take 2-5 minutes but runs in the background.")
        print()
        
        def background_training():
            try:
                logger.info("Starting background model training...")
                print("[BACKGROUND] Loading and optimizing models...", flush=True)
                
                # Load models (triggers optimization)
                inference = ModelInference()
                logger.info("Models optimized and cached")
                print("[BACKGROUND] Models optimized ✓", flush=True)
                
            except Exception as e:
                logger.error(f"Background training error: {e}")
                print(f"[BACKGROUND] Training note: {type(e).__name__}", flush=True)
        
        # Start background training
        training_thread = threading.Thread(target=background_training, daemon=True)
        training_thread.start()
        
        print()
        print("Note: Training runs in background. You can continue using the system.")
        print()
        input("Press ENTER to continue...")
    
    def show_completion(self):
        """Show setup completion summary"""
        self.clear_screen()
        print("╔" + "="*70 + "╗")
        print("║" + "SETUP COMPLETE - READY TO USE".center(70) + "║")
        print("╚" + "="*70 + "╝")
        print()
        print("Your SIVAJI Security System is now configured!")
        print()
        print("User Profile:")
        print(f"  Full Name: {self.full_name}")
        print(f"  Username: {self.username}")
        print()
        print("Authentication Methods Configured:")
        print("  ✓ Voice Biometric")
        print("  ✓ PIN Fallback")
        print()
        print("Next Steps:")
        print("  1. Lock your computer to test the system")
        print("  2. Unlock using voice authentication")
        print("  3. If voice fails, use PIN as backup")
        print()
        print("Commands:")
        print(f"  • Normal lock: Press Windows + L")
        print(f"  • Manual unlock: Run 'python main.py --mode auth'")
        print(f"  • System test: Run 'python main.py --mode test'")
        print()
        print("Setup logged to: logs/setup_wizard.log")
        print()
        input("Press ENTER to exit...")
    
    def clear_screen(self):
        """Clear console screen"""
        os.system('cls' if os.name == 'nt' else 'clear')
    
    def run(self):
        """Execute complete setup wizard"""
        try:
            logger.info("Setup wizard started")
            
            # Show welcome
            self.show_welcome()
            
            # Step 1: Initialize system
            if not self.initialize_system():
                print("\nERROR: System initialization failed!")
                return False
            
            # Step 2: Get user credentials
            self.get_user_credentials()
            
            # Step 3: Voice enrollment
            voice_success = self.setup_voice_enrollment()
            
            # Step 4: PIN setup
            pin_success = self.setup_pin_code()
            
            if not voice_success or not pin_success:
                print("\nWARNING: Setup incomplete, but system is functional")
                logger.warning("Setup wizard incomplete")
            
            # Step 5: Background training
            self.train_models_background()
            
            # Show completion
            self.show_completion()
            
            logger.info(f"Setup wizard completed for user: {self.username}")
            self.setup_complete = True
            return True
            
        except KeyboardInterrupt:
            print("\n\nSetup cancelled by user")
            logger.warning("Setup wizard cancelled")
            return False
        except Exception as e:
            print(f"\nFATAL ERROR: {e}")
            logger.error(f"Setup wizard fatal error: {e}")
            return False


def main():
    """Main entry point"""
    wizard = SetupWizard()
    success = wizard.run()
    sys.exit(0 if success else 1)


if __name__ == "__main__":
    main()
