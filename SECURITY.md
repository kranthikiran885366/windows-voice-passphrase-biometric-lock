# Security policy

The full security model, threat model, and limitations are documented in
[docs/SECURITY.md](docs/SECURITY.md).

Short version:

- VoxLock is a **post-logon session lock**, not a Windows Credential
  Provider and not pre-logon protection.
- `Ctrl+Alt+Del` remains the recovery path by design.
- Voice is a convenience factor; keep a strong Windows password, BitLocker, and
  a standard user account as the real security boundary.

Please report vulnerabilities privately to the maintainer instead of opening a
public issue with exploit details.
