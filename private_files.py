"""Private file primitives for POSIX and native Windows.

Windows uses local NTFS ACLs checked by the Windows PowerShell/.NET Framework
rather than chmod. No ACL is changed on an existing path.
"""
import os
from pathlib import Path
import stat
import re
import subprocess

class PrivateFileError(Exception):pass

_WIN_CHECK = r"""
$ErrorActionPreference='Stop'
$p=$env:MHOME_PRIVATE_PATH
$attrs=[System.IO.File]::GetAttributes($p)
if (($attrs -band [System.IO.FileAttributes]::ReparsePoint) -ne 0) { throw 'reparse' }
$isDir=(($attrs -band [System.IO.FileAttributes]::Directory) -ne 0)
if (($env:MHOME_PRIVATE_KIND -eq 'directory') -ne $isDir) { throw 'wrong type' }
$sid=[System.Security.Principal.WindowsIdentity]::GetCurrent().User
if ($isDir) { $acl=[System.IO.Directory]::GetAccessControl($p) } else { $acl=[System.IO.File]::GetAccessControl($p) }
$owner=$acl.GetOwner([System.Security.Principal.SecurityIdentifier]).Value
$allowed=@($sid.Value,'S-1-5-18','S-1-5-32-544')
if ($owner -notin $allowed) { throw 'owner' }
$rules=$acl.GetAccessRules($true,$true,[System.Security.Principal.SecurityIdentifier])
if ($null -eq $rules -or $rules.Count -eq 0) { throw 'no dacl rules' }
$ownerAccess=$false
foreach ($r in $rules) {
  if ($r.AccessControlType -eq [System.Security.AccessControl.AccessControlType]::Allow) {
    if ($r.IdentityReference.Value -notin $allowed) { throw 'broad acl' }
    if ($r.IdentityReference.Value -eq $sid.Value) { $ownerAccess=$true }
  }
}
if (-not $ownerAccess) { throw 'service user not explicit' }
[Console]::WriteLine('MHOME_PRIVATE_OK')
"""
_WIN_CREATE = r"""
$ErrorActionPreference='Stop'
$p=$env:MHOME_PRIVATE_PATH
if ([System.IO.Directory]::Exists($p) -or [System.IO.File]::Exists($p)) { throw 'exists' }
$sid=[System.Security.Principal.WindowsIdentity]::GetCurrent().User
$acl=[System.Security.AccessControl.DirectorySecurity]::new()
$acl.SetOwner($sid)
$acl.SetAccessRuleProtection($true,$false)
$inherit=[System.Security.AccessControl.InheritanceFlags]'ContainerInherit,ObjectInherit'
$prop=[System.Security.AccessControl.PropagationFlags]::None
$access=[System.Security.AccessControl.AccessControlType]::Allow
$rule=[System.Security.AccessControl.FileSystemAccessRule]::new($sid,[System.Security.AccessControl.FileSystemRights]::FullControl,$inherit,$prop,$access)
$acl.AddAccessRule($rule)
[System.IO.Directory]::CreateDirectory($p,$acl) | Out-Null
[Console]::WriteLine('MHOME_PRIVATE_OK')
"""

def _windows(script,path,kind):
    p=Path(path).absolute()
    if str(p).startswith("\\\\"):raise PrivateFileError("Network/UNC private credential paths are not allowed")
    systemroot=os.environ.get("SystemRoot")
    if not systemroot:raise PrivateFileError("Windows SystemRoot unavailable")
    exe=Path(systemroot)/"System32"/"WindowsPowerShell"/"v1.0"/"powershell.exe"
    env=dict(os.environ,MHOME_PRIVATE_PATH=str(p),MHOME_PRIVATE_KIND=kind)
    # A sanitized phase/reason helps diagnose Windows failures without leaking paths.
    phase="create directory" if script==_WIN_CREATE else "verify ACL"
    wrapped="try {\n"+script+"\n} catch { [Console]::Error.WriteLine('MHOME_PRIVATE_ERR:' + $_.Exception.GetType().Name + ':' + $_.FullyQualifiedErrorId); exit 1 }"
    try:
        r=subprocess.run([str(exe),"-NoProfile","-NonInteractive","-Command",wrapped],env=env,capture_output=True,text=True,timeout=15)
    except (OSError,subprocess.TimeoutExpired):raise PrivateFileError("Windows private ACL verification unavailable") from None
    if r.returncode!=0 or r.stdout.strip()!="MHOME_PRIVATE_OK":
        match=re.search(r"MHOME_PRIVATE_ERR:([A-Za-z0-9_]+):([A-Za-z0-9_, .-]+)",r.stderr)
        code=(match.group(1)+":"+match.group(2)[:80]) if match else "unexpected return"
        raise PrivateFileError("Windows private path "+phase+" failed ("+code+"); use a dedicated private configuration directory")

def verify_private(path,*,directory=False):
    p=Path(path)
    if os.name=="nt":
        _windows(_WIN_CHECK,p,"directory" if directory else "file")
    else:
        st=p.lstat()
        wanted=stat.S_ISDIR(st.st_mode) if directory else stat.S_ISREG(st.st_mode)
        if not wanted or st.st_uid!=os.getuid() or st.st_mode & 0o077:
            raise PrivateFileError("Private path must be owned by service user and mode 0700 directory / 0600 file or stricter")

def private_directory(path):
    p=Path(path)
    if os.name=="nt":
        if not p.exists():
            # Only the new final directory is created with a protected DACL.
            # Parent must exist; never silently alter an existing path.
            if not p.parent.is_dir():raise PrivateFileError("Create the parent directory before initializing private config")
            _windows(_WIN_CREATE,p,"directory")
        verify_private(p,directory=True)
    else:
        p.mkdir(mode=0o700,parents=True,exist_ok=True)
        if not p.is_dir() or p.is_symlink():raise PrivateFileError("Invalid config directory")
    return p

def write_private_new(path,value):
    p=Path(path)
    if os.name=="nt":verify_private(p.parent,directory=True)
    with os.fdopen(os.open(p,os.O_WRONLY|os.O_CREAT|os.O_EXCL,0o600),"w",encoding="utf-8",newline="\n") as f:
        # Empty file only until its inherited ACL has been verified.
        if os.name=="nt":verify_private(p)
        f.write(value+"\n")
