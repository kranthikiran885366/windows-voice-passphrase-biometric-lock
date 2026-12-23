"""
VoxLock command line entry point.

This is a post-logon session lock for Windows. It gates access to the current
desktop session with a locally verified voice profile and an optional PIN
fallback. It is not a Windows Credential Provider and does not replace the
Windows sign-in screen; Ctrl+Alt+Del always remains available.

Run ``python main.py --help`` (or ``python main.py <command> --help``) for the
full command list.
"""

from __future__ import annotations

import argparse
import getpass
import json
import logging
import os
import shutil
import sys
import traceback
from dataclasses import asdict
from pathlib import Path
from typing import List, Optional, Sequence

if getattr(sys, "frozen", False):
    # PyInstaller onedir build: assets and writable state live next to the exe.
    PROJECT_ROOT = Path(sys.executable).resolve().parent
else:
    PROJECT_ROOT = Path(__file__).resolve().parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from config.branding import (  # noqa: E402  (path setup must run first)
    APP_NAME,
    COPYRIGHT,
    PUBLISHER,
    REPOSITORY_URL,
    SCOPE,
    VERSION,
)

DEFAULT_CONFIG = "config/system_config.json"
EXIT_OK = 0
EXIT_ERROR = 1
EXIT_DENIED = 2
EXIT_LOCKED_OUT = 3

logger = logging.getLogger("voxlock")


# ---------------------------------------------------------------------------
# Bootstrap
# ---------------------------------------------------------------------------
def ensure_directories() -> None:
    """Create runtime directories before logging is configured."""
    for relative in (
        "logs",
        "data",
        "security/credentials",
        "security/logs",
    ):
        (PROJECT_ROOT / relative).mkdir(parents=True, exist_ok=True)


def configure_logging(debug: bool = False, quiet: bool = False) -> None:
    level = logging.DEBUG if debug else logging.INFO
    handlers: List[logging.Handler] = []
    try:
        handlers.append(
            logging.FileHandler(
                PROJECT_ROOT / "logs" / "app.log", encoding="utf-8", delay=True
            )
        )
    except OSError:
        pass
    if not quiet:
        # pythonw.exe has no stdout/stderr; only add handlers that exist.
        if sys.stderr is not None:
            handlers.append(logging.StreamHandler(sys.stderr))
    if not handlers:
        handlers.append(logging.NullHandler())
    logging.basicConfig(
        level=level,
        format="%(asctime)s %(levelname)-7s %(name)s: %(message)s",
        handlers=handlers,
    )


def println(message: str = "") -> None:
    """Print when a console is attached, otherwise write to the app log.

    The packaged build is a windowed executable with no console, so logging is
    the only way a user can see command output (for example ``doctor`` results).
    """
    if sys.stdout is not None:
        try:
            print(message, flush=True)
            return
        except Exception:
            pass
    logging.getLogger("voxlock").info(message)


def _attach_parent_console() -> None:
    """Attach the windowed packaged build to the terminal that launched it.

    A GUI-subsystem executable does not get a console from Windows. When the
    user runs ``VoxLock.exe enroll`` from cmd/PowerShell we attach to
    that console so prompts and output work. Autostart launches the app without
    a console; the call then fails harmlessly and output goes to ``logs/app.log``.
    """
    if sys.platform != "win32" or not getattr(sys, "frozen", False):
        return
    if sys.stdout is not None and sys.stdin is not None:
        return
    try:
        import ctypes

        if not ctypes.windll.kernel32.AttachConsole(-1):
            return
        if sys.stdout is None:
            sys.stdout = open(  # noqa: SIM115 - lives for the process lifetime
                "CONOUT$", "w", encoding="utf-8", buffering=1, closefd=False
            )
        if sys.stderr is None:
            sys.stderr = open(  # noqa: SIM115
                "CONOUT$", "w", encoding="utf-8", buffering=1, closefd=False
            )
        if sys.stdin is None:
            sys.stdin = open(  # noqa: SIM115
                "CONIN$", "r", encoding="utf-8", closefd=False
            )
    except Exception:
        pass


def load_config(path: str):
    from config.system_config import SystemConfig

    return SystemConfig.load_from_file(path)


# ---------------------------------------------------------------------------
# Commands
# ---------------------------------------------------------------------------
def cmd_setup(args) -> int:
    """First-run setup: directories, encryption key, model, optional enrollment."""
    from security.encryption import EncryptionManager

    ensure_directories()
    println("VoxLock setup")
    println("=" * 60)
    println(f"Project root : {PROJECT_ROOT}")
    println(f"Python       : {sys.version.split()[0]} ({sys.executable})")

    println("\n[1/4] Runtime directories OK")
    try:
        EncryptionManager()
        println("[2/4] Encryption key OK (DPAPI-protected on Windows)")
    except Exception as exc:
        println(f"[2/4] Encryption key FAILED: {exc}")
        return EXIT_ERROR

    from voice_auth.embedding_engine import SpeakerEmbedder

    embedder = SpeakerEmbedder.instance(allow_download=True)
    if embedder.is_downloaded:
        println("[3/4] Speaker model already installed")
    else:
        println("[3/4] Downloading pretrained speaker model (~85 MB, one time)...")
    try:
        embedder.load()
        println("      Speaker model ready (SpeechBrain ECAPA-TDNN, 192-D)")
    except Exception as exc:
        println(f"[3/4] Speaker model FAILED: {exc}")
        return EXIT_ERROR

    users = _enrolled_users()
    println(f"[4/4] Enrolled users: {', '.join(users) if users else 'none'}")

    if args.enroll:
        return cmd_enroll(args)

    if not users:
        println(
            "\nNext step: enroll a voice profile with\n"
            f"  python main.py enroll --user {args.user}"
        )
    else:
        println("\nSetup complete. Start the lock screen with:")
        println("  python main.py guard")
    return EXIT_OK


def cmd_enroll(args) -> int:
    from security.profile_store import validate_username
    from voice_auth.enrollment_pipeline import EnrollmentPipeline

    try:
        username = validate_username(args.user)
    except Exception as exc:
        println(f"Invalid user name: {exc}")
        return EXIT_ERROR

    config = load_config(args.config)
    pipeline = EnrollmentPipeline(
        username=username,
        config=config,
        device=args.device,
        allow_download=not args.no_download,
        debug=args.debug,
    )
    result = pipeline.run_enrollment()
    return EXIT_OK if result.success else EXIT_ERROR


def _run_gui(args, mode: str) -> int:
    from security.profile_store import ProfileStore
    from ui.lockscreen import run_lockscreen
    from windows.windows_integration import WindowsIntegration

    windows = WindowsIntegration()
    if not windows.acquire_single_instance():
        println("Another VoxLock window is already running.")
        return EXIT_OK

    config = load_config(args.config)

    # Single-user convenience: if the requested name has no profile but the
    # machine has at least one enrolled user, use the first one. This keeps
    # autostart working without hard-coding the username in the Run key.
    username = args.user
    store = ProfileStore()
    if not store.exists(username):
        users = store.list_users()
        if users:
            username = users[0]

    try:
        code = run_lockscreen(
            username=username,
            config=config,
            kiosk=not args.no_kiosk,
            device=args.device,
        )
    finally:
        windows.release_single_instance()

    if code != EXIT_OK and mode == "guard":
        ok, message = windows.lock_workstation()
        println(message)
        return EXIT_DENIED if ok else EXIT_ERROR
    return code


def cmd_onboard(args) -> int:
    """Open the first-run wizard (GUI enrollment, PIN, autostart)."""
    from ui.setup_wizard import run_setup_wizard

    config = load_config(args.config)
    return run_setup_wizard(
        config=config,
        username=getattr(args, "user", "") or "",
        device=getattr(args, "device", None),
    )


def cmd_launch(args) -> int:
    """Entry point used when the packaged app is started without arguments.

    First-time flow: no enrolled profile means the setup wizard opens. When the
    wizard finishes enrollment, the lock screen opens immediately so the new
    user can verify their voice and finish setup end to end.
    """
    from types import SimpleNamespace

    from security.profile_store import ProfileStore

    users = ProfileStore().list_users()
    if not users:
        code = cmd_onboard(args)
        if code != EXIT_OK:
            return code
        users = ProfileStore().list_users()
        if not users:
            println("No voice profile was created. First-time setup is incomplete.")
            return EXIT_ERROR
        println("\nSetup complete. Verifying your voice now…")

    # The product is scoped to one enrolled user per Windows account. If more
    # than one exists, use the first so a double-click still opens a lock screen.
    gui_args = SimpleNamespace(
        user=users[0],
        config=args.config,
        no_kiosk=False,
        device=None,
    )
    return _run_gui(gui_args, "auth")


def cmd_auth(args) -> int:
    return _run_gui(args, "auth")


def cmd_guard(args) -> int:
    return _run_gui(args, "guard")


def cmd_lock(args) -> int:
    from windows.windows_integration import lock_workstation

    ok, message = lock_workstation()
    println(message)
    return EXIT_OK if ok else EXIT_ERROR


def cmd_voice_assistant(args) -> int:
    """Open the voice assistant panel with animated 3D character.

    Provides voice-only interaction: STT, NLU, TTS, and voice-based
    authentication using the existing ECAPA verification pipeline.
    """
    from PySide6.QtWidgets import QApplication

    from config.system_config import SystemConfig
    from ui.voice_assistant_panel import VoiceAssistantPanel

    app = QApplication.instance() or QApplication(["VoxLock Voice Assistant"])
    from ui.icons import apply_app_identity

    apply_app_identity(app)

    config = SystemConfig.load_from_file(args.config)
    if not config.voice.enabled:
        println(
            "Voice assistant is disabled in configuration. Enable it with:\n"
            "  python main.py config --set voice.enabled=true"
        )
        return EXIT_OK

    panel = VoiceAssistantPanel()
    panel.setWindowTitle(f"{APP_NAME} Voice Assistant")
    from ui.icons import apply_window_icon

    apply_window_icon(panel)
    panel.show()
    app.exec()
    return EXIT_OK


def cmd_download_models(args) -> int:
    from voice_auth.embedding_engine import DEFAULT_MODEL_DIR, MODEL_SOURCE, SpeakerEmbedder

    embedder = SpeakerEmbedder.instance(allow_download=True)
    if embedder.is_downloaded and not args.force:
        size = sum(p.stat().st_size for p in DEFAULT_MODEL_DIR.glob("*") if p.is_file())
        println(f"Speaker model already installed at {DEFAULT_MODEL_DIR} ({size / 1e6:.1f} MB)")
        return EXIT_OK

    if args.force and DEFAULT_MODEL_DIR.exists():
        shutil.rmtree(DEFAULT_MODEL_DIR, ignore_errors=True)

    println(f"Downloading {MODEL_SOURCE} ...")
    try:
        embedder.download()
        embedder.load()
    except Exception as exc:
        println(f"Download failed: {exc}")
        return EXIT_ERROR

    size = sum(p.stat().st_size for p in DEFAULT_MODEL_DIR.glob("*") if p.is_file())
    println(f"Speaker model ready at {DEFAULT_MODEL_DIR} ({size / 1e6:.1f} MB)")
    return EXIT_OK


def cmd_models(args) -> int:
    from voice_auth.embedding_engine import DEFAULT_MODEL_DIR, ENGINE_NAME, MODEL_SOURCE

    installed = (DEFAULT_MODEL_DIR / "hyperparams.yaml").exists()
    println(f"Engine  : {ENGINE_NAME}")
    println(f"Source  : {MODEL_SOURCE}")
    println(f"Location: {DEFAULT_MODEL_DIR}")
    println(f"Status  : {'installed' if installed else 'not installed'}")
    if installed:
        size = sum(p.stat().st_size for p in DEFAULT_MODEL_DIR.glob("*") if p.is_file())
        println(f"Size    : {size / 1e6:.1f} MB")
    return EXIT_OK if installed else EXIT_ERROR


def cmd_devices(args) -> int:
    from voice_auth.audio_capture import MicrophoneError, list_input_devices

    try:
        devices = list_input_devices()
    except MicrophoneError as exc:
        println(f"No microphone backend: {exc}")
        return EXIT_ERROR

    if not devices:
        println("No input devices found.")
        return EXIT_ERROR

    println("Input devices:")
    for device in devices:
        marker = " (default)" if device.is_default else ""
        println(
            f"  [{device.index}] {device.name}{marker} "
            f"- {device.channels} ch @ {device.default_samplerate:.0f} Hz"
        )
    return EXIT_OK


def cmd_status(args) -> int:
    from security.lockout_manager import LockoutManager
    from security.pin_auth import PINAuthenticationSystem
    from security.profile_store import ProfileError, ProfileStore
    from voice_auth.embedding_engine import DEFAULT_MODEL_DIR
    from windows.windows_integration import WindowsIntegration

    config = load_config(args.config)
    store = ProfileStore()
    windows = WindowsIntegration()
    pins = PINAuthenticationSystem()
    lockout = LockoutManager(
        max_attempts=config.security.max_failed_attempts,
        lockout_duration_minutes=config.security.lockout_duration_minutes,
    )

    println("VoxLock status")
    println("=" * 60)
    println(f"Model installed   : {'yes' if (DEFAULT_MODEL_DIR / 'hyperparams.yaml').exists() else 'no'}")
    println(f"Autostart         : {'yes' if windows.is_autostart_installed() else 'no'}")
    println(f"Kiosk configured  : {'yes' if config.ui.kiosk else 'no'}")
    println(f"Failed attempts   : {config.security.max_failed_attempts} before lockout")
    println(f"Lockout duration  : {config.security.lockout_duration_minutes} minutes")

    users = store.list_users()
    println(f"\nEnrolled users    : {len(users)}")
    for username in users:
        try:
            profile = store.load(username)
            println(
                f"  - {username}: {profile.get('num_samples', 0)} samples, "
                f"threshold {float(profile.get('threshold', 0)):.2f}, "
                f"engine {profile.get('engine', 'unknown')}"
            )
        except ProfileError as exc:
            println(f"  - {username}: unreadable ({exc})")

        status = pins.get_pin_status(username)
        locked = lockout.is_locked(username)
        println(
            f"      PIN {'set' if status['pin_set'] else 'not set'} · "
            f"{'LOCKED OUT' if locked else 'not locked out'}"
        )

    if not users and not args.quiet:
        println("\nEnroll a user with: python main.py enroll --user <name>")
    return EXIT_OK


def cmd_setup_pin(args) -> int:
    from security.audit_logger import AuditLogger
    from security.pin_auth import PINAuthenticationSystem

    pin = args.pin
    if not pin:
        pin = getpass.getpass("New PIN (6-12 digits): ").strip()
        confirm = getpass.getpass("Confirm PIN: ").strip()
        if pin != confirm:
            println("PINs do not match.")
            return EXIT_ERROR

    pins = PINAuthenticationSystem(audit_logger=AuditLogger())
    if not pins.set_user_pin(args.user, pin):
        println("PIN must be 6-12 digits.")
        return EXIT_ERROR

    println(f"PIN set for {args.user}.")
    return EXIT_OK


def cmd_verify_pin(args) -> int:
    from security.audit_logger import AuditLogger
    from security.pin_auth import PINAuthenticationSystem

    pin = args.pin or getpass.getpass("PIN: ").strip()
    result = PINAuthenticationSystem(audit_logger=AuditLogger()).verify_pin(
        args.user, pin
    )
    println(result.get("reason", ""))
    if result.get("authenticated"):
        return EXIT_OK
    return EXIT_LOCKED_OUT if result.get("locked_out") else EXIT_DENIED


def cmd_reset_user(args) -> int:
    from security.lockout_manager import LockoutManager
    from security.pin_auth import PINAuthenticationSystem
    from security.profile_store import ProfileStore

    store = ProfileStore()
    removed = store.delete(args.user)
    PINAuthenticationSystem().remove_user_pin(args.user)
    LockoutManager().clear_user(args.user)
    println(
        f"Reset {'complete' if removed else 'complete (no voice profile found)'} "
        f"for {args.user}."
    )
    return EXIT_OK


def cmd_verify_file(args) -> int:
    """Verify a WAV file. Useful for support and automated tests."""
    import numpy as np
    import soundfile as sf

    from voice_auth.verification_pipeline import VerificationPipeline

    path = Path(args.file)
    if not path.exists():
        println(f"File not found: {path}")
        return EXIT_ERROR
    try:
        audio, sr = sf.read(str(path), dtype="float32", always_2d=False)
    except Exception as exc:
        println(f"Could not read {path}: {exc}")
        return EXIT_ERROR

    audio = np.asarray(audio, dtype=np.float32)
    if audio.ndim > 1:
        audio = audio.mean(axis=1)

    config = load_config(args.config)
    result = VerificationPipeline(args.user, config=config).verify_audio(audio, sr=sr)
    println(json.dumps(result, indent=2, default=float))
    return EXIT_OK if result.get("authenticated") else EXIT_DENIED


def cmd_doctor(args) -> int:
    import platform

    from voice_auth.embedding_engine import DEFAULT_MODEL_DIR

    println(f"{APP_NAME} {VERSION} diagnostics ({PUBLISHER})")
    println("=" * 60)
    println(f"[INFO] OS: {platform.platform()} ({platform.machine()})")
    println(f"[INFO] Python: {sys.version.split()[0]} ({sys.executable})")
    failures = 0

    def report(name: str, ok: bool, detail: str = "") -> None:
        nonlocal failures
        failures += 0 if ok else 1
        println(f"[{'PASS' if ok else 'FAIL'}] {name}" + (f": {detail}" if detail else ""))

    report("Python >= 3.10", sys.version_info >= (3, 10), sys.version.split()[0])
    report("64-bit Python", sys.maxsize > 2**32, platform.machine())

    for module in ("numpy", "librosa", "soundfile", "sounddevice", "torch", "speechbrain", "cryptography", "PySide6"):
        try:
            __import__(module)
            report(f"import {module}", True)
        except Exception as exc:
            report(f"import {module}", False, str(exc))

    report(
        "Speaker model",
        (DEFAULT_MODEL_DIR / "hyperparams.yaml").exists(),
        str(DEFAULT_MODEL_DIR),
    )

    if getattr(args, "load_model", False):
        try:
            from voice_auth.embedding_engine import SpeakerEmbedder

            embedder = SpeakerEmbedder.instance(allow_download=False)
            embedder.load()
            report("Speaker model load", True, "ECAPA-TDNN ready")
        except Exception as exc:
            report("Speaker model load", False, str(exc))

    try:
        from security.encryption import EncryptionManager

        manager = EncryptionManager()
        token = manager.encrypt_data("diagnostic")
        ok = manager.decrypt_data(token) == "diagnostic"
        report("Encryption round-trip", ok)
    except Exception as exc:
        report("Encryption round-trip", False, str(exc))

    try:
        from voice_auth.audio_capture import MicrophoneError, list_input_devices

        devices = list_input_devices()
        if getattr(args, "skip_hardware", False):
            println(f"[INFO] Microphone: {len(devices)} input device(s) (hardware check skipped)")
        else:
            report("Microphone", bool(devices), f"{len(devices)} input device(s)" if devices else "none found")
    except MicrophoneError as exc:
        if getattr(args, "skip_hardware", False):
            println(f"[INFO] Microphone: skipped ({exc})")
        else:
            report("Microphone", False, str(exc))

    try:
        from windows.windows_integration import WindowsIntegration

        windows = WindowsIntegration()
        report("Autostart", True, "installed" if windows.is_autostart_installed() else "not installed")
        println(f"[INFO] Project root: {PROJECT_ROOT}")
    except Exception as exc:
        report("Windows integration", False, str(exc))

    try:
        from windows.windows_integration import smart_app_control_state

        sac = smart_app_control_state()
        if sac in {"on", "evaluation"}:
            println(
                f"[WARN] Smart App Control: {sac} - unsigned builds may be blocked. "
                "Use a signed release or allow the app in Windows Security."
            )
        else:
            println(f"[INFO] Smart App Control: {sac}")
    except Exception as exc:
        println(f"[INFO] Smart App Control: unknown ({exc})")

    users = _enrolled_users()
    println(
        f"[INFO] Enrolled profile: {', '.join(users) if users else 'none (run `onboard` to enroll)'}"
    )

    println("-" * 60)
    println(f"Result: {'all checks passed' if failures == 0 else f'{failures} check(s) failed'}")
    return EXIT_OK if failures == 0 else EXIT_ERROR


def cmd_config(args) -> int:
    config = load_config(args.config)

    if args.show or not any([args.set_key, args.save]):
        println(json.dumps(asdict(config), indent=2, default=str))

    if args.set_key:
        for assignment in args.set_key:
            if "=" not in assignment:
                println(f"Invalid assignment (expected key=value): {assignment}")
                return EXIT_ERROR
            key, value = assignment.split("=", 1)
            section, _, field = key.partition(".")
            if not field or not hasattr(config, section):
                println(f"Unknown setting: {key}")
                return EXIT_ERROR
            target = getattr(config, section)
            if not hasattr(target, field):
                println(f"Unknown setting: {key}")
                return EXIT_ERROR
            current = getattr(target, field)
            try:
                lowered = value.strip().lower()
                if lowered in ("none", "null") and (
                    current is None or field in {"input_device"}
                ):
                    parsed = None
                elif isinstance(current, bool):
                    parsed = lowered in ("1", "true", "yes", "on")
                elif isinstance(current, int):
                    parsed = int(value)
                elif isinstance(current, float):
                    parsed = float(value)
                elif current is None:
                    if lowered in ("none", "null", ""):
                        parsed = None
                    elif lowered.lstrip("-").isdigit():
                        parsed = int(lowered)
                    else:
                        try:
                            parsed = float(lowered)
                        except ValueError:
                            parsed = value
                else:
                    parsed = value
            except ValueError:
                println(f"Invalid value for {key}: {value}")
                return EXIT_ERROR
            setattr(target, field, parsed)

    if args.save or args.set_key:
        config.save_to_file(args.config)
        println(f"\nSaved configuration to {args.config}")
    return EXIT_OK


def cmd_autostart_install(args) -> int:
    from windows.windows_integration import WindowsIntegration

    ok, message = WindowsIntegration().install_autostart(
        mode=args.mode, user=args.user
    )
    println(message)
    return EXIT_OK if ok else EXIT_ERROR


def cmd_autostart_remove(args) -> int:
    from windows.windows_integration import WindowsIntegration

    ok, message = WindowsIntegration().remove_autostart()
    println(message)
    return EXIT_OK if ok else EXIT_ERROR


def cmd_audit(args) -> int:
    from security.audit_logger import AuditLogger

    username = None if args.all or not args.user else args.user
    entries = AuditLogger().read_logs(num_entries=args.limit, username=username)
    if not entries:
        println("No audit entries found.")
        return EXIT_OK
    for entry in entries:
        println(json.dumps(entry, default=str))
    return EXIT_OK


def cmd_evaluate(args) -> int:
    """Measure FAR/FRR/EER on labelled genuine and impostor recordings."""
    from voice_auth.evaluation import evaluate_profile, format_report, report_to_json

    genuine = Path(args.genuine)
    impostor = Path(args.impostor)
    if not genuine.is_dir():
        println(f"Genuine folder not found: {genuine}")
        return EXIT_ERROR
    if not impostor.is_dir():
        println(f"Impostor folder not found: {impostor}")
        return EXIT_ERROR

    try:
        config = load_config(args.config)
        report = evaluate_profile(
            args.user,
            genuine,
            impostor,
            default_threshold=config.security.default_similarity_threshold,
            max_files=args.max_files,
        )
    except Exception as exc:  # noqa: BLE001 - reported to the user
        println(f"Evaluation failed: {exc}")
        return EXIT_ERROR

    println(format_report(report))
    if args.json:
        output = Path(args.json)
        output.parent.mkdir(parents=True, exist_ok=True)
        output.write_text(report_to_json(report), encoding="utf-8")
        println(f"JSON report written to {output}")

    summary = report.summary()
    if summary["far_at_threshold"] is None or summary["frr_at_threshold"] is None:
        return EXIT_ERROR
    return EXIT_OK


def _prompt_passphrase(confirm: bool) -> Optional[str]:
    passphrase = getpass.getpass("Backup passphrase (min 8 characters): ")
    if not passphrase:
        return None
    if confirm and passphrase != getpass.getpass("Confirm passphrase: "):
        println("Passphrases do not match.")
        return None
    return passphrase


def cmd_backup(args) -> int:
    from datetime import datetime, timezone

    from security.backup import BackupError, create_backup

    passphrase = args.passphrase or _prompt_passphrase(confirm=True)
    if not passphrase:
        return EXIT_ERROR

    output = args.output
    if not output:
        stamp = datetime.now(timezone.utc).strftime("%Y%m%d-%H%M%S")
        output = str(Path("data") / "backups" / f"voice-lock-{stamp}.svlbak")
    try:
        path = create_backup(output, passphrase, root=PROJECT_ROOT)
    except BackupError as exc:
        println(f"Backup failed: {exc}")
        return EXIT_ERROR
    println(f"Backup written to {path}")
    println("Keep the passphrase safe. It is not stored anywhere and cannot be recovered.")
    return EXIT_OK


def cmd_backup_info(args) -> int:
    from security.backup import BackupError, backup_info

    passphrase = args.passphrase or getpass.getpass("Backup passphrase: ")
    try:
        info = backup_info(args.input, passphrase)
    except BackupError as exc:
        println(f"Could not read backup: {exc}")
        return EXIT_ERROR
    println(json.dumps(info, indent=2, default=str))
    return EXIT_OK


def cmd_restore(args) -> int:
    from security.backup import BackupError, restore_backup

    passphrase = args.passphrase or getpass.getpass("Backup passphrase: ")
    try:
        restored = restore_backup(
            args.input, passphrase, root=PROJECT_ROOT, force=args.force
        )
    except BackupError as exc:
        println(f"Restore failed: {exc}")
        return EXIT_ERROR
    println(f"Restored {len(restored)} file(s):")
    for name in restored:
        println(f"  {name}")
    println("Restart VoxLock or re-run `doctor` to confirm the profile is readable.")
    return EXIT_OK


def cmd_rotate_key(args) -> int:
    from security.key_rotation import RotationError, rotate_master_key

    try:
        result = rotate_master_key(root=PROJECT_ROOT)
    except RotationError as exc:
        println(f"Key rotation failed: {exc}")
        return EXIT_ERROR
    println("Master key rotated.")
    println(f"Re-encrypted {len(result['rotated_files'])} file(s).")
    println(f"Previous key and files backed up to {result['backup_dir']}")
    return EXIT_OK


def cmd_support_bundle(args) -> int:
    """Create a zip with diagnostics, logs, and config for support.

    Secrets are excluded by design: no master key, no profiles, no PIN hashes,
    and no raw audit entries. Users should still review the archive before
    sharing it because logs can contain local usernames and paths.
    """
    import platform
    import zipfile
    from datetime import datetime, timezone

    from security.audit_logger import AuditLogger
    from security.profile_store import ProfileStore

    stamp = datetime.now(timezone.utc).strftime("%Y%m%d-%H%M%S")
    output = Path(args.output or (Path("data") / "support" / f"support-{stamp}.zip"))
    output.parent.mkdir(parents=True, exist_ok=True)

    lines = [
        "VoxLock support bundle",
        f"Created: {datetime.now(timezone.utc).isoformat()}",
        f"App version: 1.0.0",
        f"Platform: {platform.platform()}",
        f"Python: {sys.version.split()[0]}",
        f"Frozen build: {bool(getattr(sys, 'frozen', False))}",
        f"Executable: {sys.executable}",
        f"Project root: {PROJECT_ROOT}",
        "",
        "Packages:",
    ]
    for module in ("numpy", "scipy", "librosa", "soundfile", "sounddevice", "torch", "speechbrain", "cryptography", "PySide6"):
        try:
            imported = __import__(module)
            lines.append(f"  {module}: {getattr(imported, '__version__', 'unknown')}")
        except Exception as exc:  # noqa: BLE001
            lines.append(f"  {module}: NOT AVAILABLE ({exc})")

    try:
        from voice_auth.embedding_engine import DEFAULT_MODEL_DIR

        lines += ["", f"Speaker model directory: {DEFAULT_MODEL_DIR}"]
        lines.append(
            f"Speaker model present: {(DEFAULT_MODEL_DIR / 'hyperparams.yaml').exists()}"
        )
    except Exception as exc:  # noqa: BLE001
        lines += ["", f"Speaker model check failed: {exc}"]

    try:
        lines += ["", f"Enrolled profiles: {', '.join(ProfileStore().list_users()) or 'none'}"]
    except Exception as exc:  # noqa: BLE001
        lines += ["", f"Profile check failed: {exc}"]

    try:
        stats = AuditLogger().get_statistics()
        lines += ["", f"Audit statistics: {json.dumps(stats, default=str)}"]
    except Exception as exc:  # noqa: BLE001
        lines += ["", f"Audit statistics failed: {exc}"]

    try:
        from voice_auth.audio_capture import MicrophoneError, list_input_devices

        devices = list_input_devices()
        lines += ["", "Input devices:"]
        for device in devices:
            lines.append(
                f"  [{device.index}] {device.name} "
                f"({device.channels} ch, default={device.is_default})"
            )
    except MicrophoneError as exc:
        lines += ["", f"Microphone check failed: {exc}"]

    try:
        from windows.windows_integration import WindowsIntegration

        windows = WindowsIntegration()
        lines += [
            "",
            f"Autostart installed: {windows.is_autostart_installed()}",
            f"Autostart command: {windows.autostart_command()}",
        ]
    except Exception as exc:  # noqa: BLE001
        lines += ["", f"Windows integration check failed: {exc}"]

    try:
        lines += [
            "",
            "Effective configuration:",
            json.dumps(asdict(load_config(args.config)), indent=2, default=str),
        ]
    except Exception as exc:  # noqa: BLE001
        lines += ["", f"Configuration check failed: {exc}"]

    with zipfile.ZipFile(output, "w", zipfile.ZIP_DEFLATED) as archive:
        archive.writestr("diagnostics.txt", "\n".join(lines) + "\n")
        app_log = PROJECT_ROOT / "logs" / "app.log"
        if app_log.is_file():
            archive.write(app_log, arcname="logs/app.log")
        archive.writestr(
            "README.txt",
            "This bundle contains diagnostics and the application log.\n"
            "It does not contain voice profiles, the master key, PIN hashes, or\n"
            "raw audit entries. Review diagnostics.txt and logs/app.log before\n"
            "sharing; they can include local usernames and file paths.\n",
        )

    println(f"Support bundle written to {output}")
    println("Review the contents before sharing; it includes local paths and usernames.")
    return EXIT_OK


def cmd_about(args) -> int:
    import platform

    println(f"{APP_NAME} {VERSION}")
    println(f"Publisher : {PUBLISHER}")
    println(f"Copyright : {COPYRIGHT}")
    println(f"Platform  : {platform.system()} {platform.release()} ({platform.machine()})")
    println(f"Python    : {sys.version.split()[0]}")
    println(f"Repository: {REPOSITORY_URL}")
    println("")
    println(SCOPE)
    return EXIT_OK


def cmd_users(args) -> int:
    users = _enrolled_users()
    if not users:
        println("No voice profiles are enrolled on this PC.")
        println("Run `onboard` to create one, or `restore --input FILE` to import a backup.")
        return EXIT_OK

    try:
        from security.pin_auth import PINAuthenticationSystem

        pins = PINAuthenticationSystem()
    except Exception:
        pins = None

    println(f"Voice profiles on this PC ({len(users)}):")
    for name in users:
        has_pin = False
        if pins is not None:
            try:
                has_pin = pins.has_pin(name)
            except Exception:
                has_pin = False
        println(f"  {name} - PIN fallback: {'set' if has_pin else 'not set'}")

    println("")
    println("Each Windows account has its own profiles, autostart entry, and audit log.")
    println("Use `auth --user NAME` to unlock this PC as that profile.")
    println("Use `backup` and `restore` to move a profile to another PC.")
    return EXIT_OK


def cmd_version(args) -> int:
    println(f"{APP_NAME} {VERSION}")
    println(f"Publisher: {PUBLISHER}")
    println("Post-logon voice session lock for Windows")
    return EXIT_OK


def _enrolled_users() -> List[str]:
    try:
        from security.profile_store import ProfileStore

        return ProfileStore().list_users()
    except Exception:
        return []


# ---------------------------------------------------------------------------
# Argument parsing
# ---------------------------------------------------------------------------
def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="voxlock",
        description=(
            f"{APP_NAME} - a local, post-logon voice session lock for Windows. "
            "Voice profiles and audit data stay on this PC."
        ),
    )
    parser.add_argument("--config", default=DEFAULT_CONFIG, help="configuration file")
    parser.add_argument("--debug", action="store_true", help="verbose logging")
    parser.add_argument("--version", action="version", version=f"{APP_NAME} {VERSION}")

    sub = parser.add_subparsers(dest="command")

    def add(name: str, func, help_text: str, aliases: Sequence[str] = ()):
        p = sub.add_parser(name, aliases=list(aliases), help=help_text)
        p.set_defaults(func=func)
        # Accepted after the subcommand as well, without clobbering the value
        # parsed before it.
        p.add_argument("--config", default=argparse.SUPPRESS, help=argparse.SUPPRESS)
        p.add_argument("--debug", action="store_true", default=argparse.SUPPRESS,
                       help=argparse.SUPPRESS)
        return p

    p = add("setup", cmd_setup, "prepare directories, key, model, and optionally enroll")
    p.add_argument("--user", default="authorized_user")
    p.add_argument("--device", type=int, default=None)
    p.add_argument("--no-download", action="store_true")
    p.add_argument("--enroll", action="store_true", help="continue into enrollment")

    p = add("enroll", cmd_enroll, "enroll a voice profile from the microphone")
    p.add_argument("--user", default="authorized_user")
    p.add_argument("--device", type=int, default=None, help="input device index")
    p.add_argument("--no-download", action="store_true")

    for name, func, text in (
        ("auth", cmd_auth, "show the voice lock screen"),
        ("guard", cmd_guard, "autostart mode: lock screen, lock Windows on failure"),
    ):
        p = add(name, func, text)
        p.add_argument("--user", default="authorized_user")
        p.add_argument("--device", type=int, default=None)
        p.add_argument("--no-kiosk", action="store_true")

    add("lock", cmd_lock, "lock the Windows workstation immediately")
    p = add(
        "voice-assistant",
        cmd_voice_assistant,
        "open the voice assistant panel with animated 3D character",
    )
    p.add_argument(
        "--user", default="authorized_user", help="profile for voice authentication"
    )
    add("download-models", cmd_download_models, "download the pretrained speaker model")
    sub.choices["download-models"].add_argument("--force", action="store_true")
    add("models", cmd_models, "show speaker model status")
    add("devices", cmd_devices, "list microphone input devices")
    p = add("status", cmd_status, "show model, users, PIN, and autostart status")
    p.add_argument("--quiet", action="store_true")

    p = add("setup-pin", cmd_setup_pin, "set the PIN fallback for a user")
    p.add_argument("--user", default="authorized_user")
    p.add_argument("--pin", default=None)

    p = add("verify-pin", cmd_verify_pin, "verify a PIN from the command line")
    p.add_argument("--user", default="authorized_user")
    p.add_argument("--pin", default=None)

    p = add("reset-user", cmd_reset_user, "remove a profile, PIN, and lockout state")
    p.add_argument("--user", required=True)

    p = add("verify-file", cmd_verify_file, "verify a WAV file against a profile")
    p.add_argument("--user", default="authorized_user")
    p.add_argument("--file", required=True)

    p = add(
        "evaluate",
        cmd_evaluate,
        "measure FAR/FRR/EER on labelled genuine and impostor WAV folders",
    )
    p.add_argument("--user", default="authorized_user")
    p.add_argument("--genuine", required=True, help="folder of enrolled-speaker clips")
    p.add_argument("--impostor", required=True, help="folder of other-speaker clips")
    p.add_argument("--max-files", type=int, default=None)
    p.add_argument("--json", default=None, help="write the full report as JSON")

    p = add("backup", cmd_backup, "create a passphrase-encrypted backup of profiles")
    p.add_argument("--output", default=None)
    p.add_argument("--passphrase", default=None, help="for automation; otherwise prompt")

    p = add("backup-info", cmd_backup_info, "show metadata for a backup file")
    p.add_argument("--input", required=True)
    p.add_argument("--passphrase", default=None)

    p = add("restore", cmd_restore, "restore profiles from a backup file")
    p.add_argument("--input", required=True)
    p.add_argument("--passphrase", default=None)
    p.add_argument("--force", action="store_true", help="replace existing profiles")

    add("rotate-key", cmd_rotate_key, "rotate the master key and re-encrypt stored data")

    p = add(
        "support-bundle",
        cmd_support_bundle,
        "create a zip of diagnostics and logs for support (no secrets)",
    )
    p.add_argument("--output", default=None)

    add("doctor", cmd_doctor, "run environment and system diagnostics")
    sub.choices["doctor"].add_argument(
        "--load-model",
        action="store_true",
        help="also load the speaker model (slow, validates packaged builds)",
    )
    sub.choices["doctor"].add_argument(
        "--skip-hardware",
        action="store_true",
        help="skip the microphone check (use on headless/CI machines)",
    )

    p = add("config", cmd_config, "show or update configuration")
    p.add_argument("--show", action="store_true")
    p.add_argument("--save", action="store_true")
    p.add_argument(
        "--set",
        dest="set_key",
        action="append",
        metavar="SECTION.FIELD=VALUE",
        help="set a value, for example security.max_failed_attempts=5",
    )

    p = add("install-autostart", cmd_autostart_install, "start VoxLock at Windows sign-in")
    p.add_argument("--mode", default="guard", choices=["guard", "auth"])
    p.add_argument("--user", default=None, help="profile to unlock at startup")

    add("uninstall-autostart", cmd_autostart_remove, "remove the autostart entry")
    p = add("audit", cmd_audit, "print recent decrypted audit entries")
    p.add_argument("--user", default=None)
    p.add_argument("--all", action="store_true", help="include every user")
    p.add_argument("--limit", type=int, default=20)

    p = add("onboard", cmd_onboard, "open the first-run setup wizard (GUI)")
    p.add_argument("--user", default="")
    p.add_argument("--device", type=int, default=None)

    add(
        "launch",
        cmd_launch,
        "open the app: setup wizard when no profile exists, otherwise the lock screen",
    )

    add("version", cmd_version, "print version information")
    add("about", cmd_about, "print publisher, version, platform, and product scope")
    add("users", cmd_users, "list voice profiles enrolled on this PC")

    return parser


def _apply_legacy_mode(argv: List[str]) -> List[str]:
    """Map the old ``--mode X`` / ``--username`` interface onto subcommands."""
    normalised: List[str] = []
    for token in argv:
        if token == "--username":
            normalised.append("--user")
        elif token in ("--enable-face", "--enable-iris"):
            # Experimental biometrics are not part of the product path.
            continue
        else:
            normalised.append(token)
    argv = normalised

    if "--mode" not in argv:
        return argv

    index = argv.index("--mode")
    if index + 1 >= len(argv):
        return argv

    legacy = argv[index + 1]
    rest = argv[:index] + argv[index + 2:]
    mapping = {
        "auth": "auth",
        "enroll": "enroll",
        "guard": "guard",
        "setup": "setup",
        "test": "doctor",
        "doctor": "doctor",
        "config": "config",
        "setup-pin": "setup-pin",
        "verify-pin": "verify-pin",
        "lock": "lock",
        "status": "status",
        "download-models": "download-models",
    }
    subcommand = mapping.get(legacy)
    if subcommand is None:
        println(f"Unknown legacy mode: {legacy}")
        return ["--help"]
    return [subcommand] + rest


def main(argv: Optional[Sequence[str]] = None) -> int:
    _attach_parent_console()
    os.chdir(PROJECT_ROOT)
    ensure_directories()
    argv = list(sys.argv[1:] if argv is None else argv)
    argv = _apply_legacy_mode(argv)
    if not argv and getattr(sys, "frozen", False):
        # A double-click of the packaged executable is the consumer entry point.
        argv = ["launch"]

    parser = build_parser()
    args, extra = parser.parse_known_args(argv)
    if extra:
        parser.error(f"unrecognized arguments: {' '.join(extra)}")

    configure_logging(debug=args.debug)
    logger.info("VoxLock started: %s", " ".join(argv) if argv else "no arguments")

    if getattr(args, "func", None) is None:
        parser.print_help()
        return EXIT_OK
    try:
        return int(args.func(args))
    except KeyboardInterrupt:
        println("\nCancelled.")
        return EXIT_ERROR
    except Exception as exc:
        logger.error("Unhandled error: %s", exc)
        if args.debug:
            traceback.print_exc()
        println(f"Error: {exc}")
        return EXIT_ERROR


if __name__ == "__main__":
    sys.exit(main())
