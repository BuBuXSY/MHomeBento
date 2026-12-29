#!/usr/bin/env python3
"""Owner-operated native/container maintenance: offline private snapshots and staged recovery.

No package/network/service changes. A snapshot of a stopped service is not a
database-consistency guarantee if the operator did not really stop all writers.
"""
import argparse
import ast
import hashlib
import json
import os
from pathlib import Path, PurePosixPath
import re
import shutil
import stat
import sys
import unicodedata
from datetime import datetime, timezone

from private_files import private_directory, verify_private, PrivateFileError
from mhomebento import Gateway, Rejected, VERSION
from mcp_client import ReadLink, LinkError

SCHEMA = 1
MAX_FILES = 20_000
MAX_MIB = 32_768
MAX_MANIFEST = 8 * 1024 * 1024
VERSION_RE = re.compile(r"[0-9]{1,4}(?:\.[0-9]{1,4}){2}")
IMAGE_RE = re.compile(r"(?:[a-z0-9][a-z0-9.-]*(?::[0-9]+)?/)?(?:[a-z0-9][a-z0-9._-]*/)*[a-z0-9][a-z0-9._-]*(?::[A-Za-z0-9._-]+)?@sha256:[0-9a-f]{64}")
WIN_RESERVED = {"CON", "PRN", "AUX", "NUL", *(f"COM{i}" for i in range(1,10)), *(f"LPT{i}" for i in range(1,10))}

class MaintenanceError(Exception):
    pass

def deny(msg):
    raise MaintenanceError(msg)

def link_like(st):
    return stat.S_ISLNK(st.st_mode) or bool(getattr(st, "st_file_attributes", 0) & getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0))

def no_links(p):
    for part in (p, *p.parents):
        try:
            st = part.lstat()
        except FileNotFoundError:
            continue
        if link_like(st):
            deny("Symbolic link/reparse point refused")

def local_directory(path, *, new=False, private=True):
    p = Path(path)
    if (not p.is_absolute() or p == p.parent or ".." in p.parts
        or str(p).startswith(("//", "\\\\")) or (os.name == "nt" and ":" in str(p)[2:])):
        deny("Choose a dedicated absolute local physical directory")
    no_links(p)
    if new:
        if p.exists() or not p.parent.is_dir():
            deny("Choose a new destination with an existing parent")
    elif not p.is_dir():
        deny("Source directory does not exist")
    elif private:
        verify_private(p, directory=True)
    return p

def distinct(a, b):
    if a == b or a in b.parents or b in a.parents:
        deny("Source and destination must not overlap")

def create_private(p):
    # Exclusive directory creation on POSIX; the NTFS helper verifies a protected DACL.
    if os.name == "nt":
        if p.exists() or p.is_symlink():
            deny("Existing destination refused")
        private_directory(p)
    else:
        p.mkdir(mode=0o700)
    verify_private(p, directory=True)

def safe_rel(s):
    if not isinstance(s, str) or not s or len(s) > 1024 or "\\" in s:
        deny("Unsafe relative snapshot path")
    parts = s.split("/")
    if any(part in ("", ".", "..") or part.rstrip(" .") != part or
           any(ch in '<>:"|?*' or ord(ch) < 32 or 127 <= ord(ch) < 160 for ch in part) or
           part.split(".")[0].upper() in WIN_RESERVED for part in parts):
        deny("Unsafe/non-portable relative snapshot path")
    return PurePosixPath(s)

def signature(st):
    return (st.st_dev, st.st_ino, st.st_size, st.st_mtime_ns, st.st_ctime_ns)

if os.name == "nt":
    # On Windows Python's path stat and CRT descriptor stat can return different
    # device/index/timestamps for the same unchanged NTFS file. Use the *same*
    # Win32 handle queries for both, not a reduced timestamp-only comparison.
    import ctypes as _ct
    from ctypes import wintypes as _wt
    import msvcrt as _ms

    class _FileBasicInfo(_ct.Structure):
        _fields_=[("CreationTime",_ct.c_longlong),("LastAccessTime",_ct.c_longlong),
                  ("LastWriteTime",_ct.c_longlong),("ChangeTime",_ct.c_longlong),
                  ("FileAttributes",_wt.DWORD)]

    class _FileStandardInfo(_ct.Structure):
        _fields_=[("AllocationSize",_ct.c_longlong),("EndOfFile",_ct.c_longlong),
                  ("NumberOfLinks",_wt.DWORD),("DeletePending",_ct.c_ubyte),
                  ("Directory",_ct.c_ubyte)]

    class _FileIdInfo(_ct.Structure):
        _fields_=[("VolumeSerialNumber",_ct.c_ulonglong),("FileId",_ct.c_ubyte*16)]

    _k32=_ct.WinDLL("kernel32",use_last_error=True)
    _create=_k32.CreateFileW
    _create.argtypes=[_wt.LPCWSTR,_wt.DWORD,_wt.DWORD,_wt.LPVOID,_wt.DWORD,_wt.DWORD,_wt.HANDLE]
    _create.restype=_wt.HANDLE
    _close=_k32.CloseHandle
    _close.argtypes=[_wt.HANDLE]
    _close.restype=_wt.BOOL
    _get_info=_k32.GetFileInformationByHandleEx
    _get_info.argtypes=[_wt.HANDLE,_ct.c_int,_wt.LPVOID,_wt.DWORD]
    _get_info.restype=_wt.BOOL
    _get_type=_k32.GetFileType
    _get_type.argtypes=[_wt.HANDLE]
    _get_type.restype=_wt.DWORD

    def _win_open(p, *, read):
        # OPEN_EXISTING | FILE_FLAG_OPEN_REPARSE_POINT; no final symlink follow.
        # Reading additionally denies new/existing write or delete sharing; the
        # cold-backup assertion remains mandatory across the complete tree.
        handle=_create(str(p),0x80000000 if read else 0x80,1 if read else 7,
                       None,3,0x00200000,None)
        if handle in (None,_ct.c_void_p(-1).value):
            deny("Windows local file open failed; check permissions or stop writers")
        return handle

    def _win_signature(handle):
        if _get_type(handle)!=1: # FILE_TYPE_DISK
            deny("Only ordinary single-link disk files may be copied")
        basic=_FileBasicInfo(); standard=_FileStandardInfo(); ident=_FileIdInfo()
        # FILE_INFO_BY_HANDLE_CLASS: FileBasicInfo=0, FileStandardInfo=1, FileIdInfo=18.
        for cls,obj in ((0,basic),(1,standard),(18,ident)):
            if not _get_info(handle,cls,_ct.byref(obj),_ct.sizeof(obj)):
                deny("Windows file identity metadata unavailable; cannot verify safely")
        file_id=bytes(ident.FileId)
        if (basic.FileAttributes & (0x10|0x400) or standard.Directory or
            standard.DeletePending or standard.NumberOfLinks!=1 or standard.EndOfFile<0 or
            not any(file_id)):
            deny("Only ordinary single-link non-reparse files may be copied")
        # FileIdInfo supplies the full volume serial and 128-bit file identity;
        # FileBasicInfo provides native 100 ns LastWriteTime and ChangeTime.
        # Never compare access time: the verification read itself can update it.
        return (ident.VolumeSerialNumber,file_id,standard.EndOfFile,
                basic.LastWriteTime,basic.ChangeTime,basic.CreationTime)

def file_signature(p):
    no_links(p)
    st=p.lstat()
    if link_like(st) or not stat.S_ISREG(st.st_mode):
        deny("Only ordinary single-link files may be copied")
    if os.name=="nt":
        # Native handle metadata verifies link count, type and reparse status.
        h=_win_open(p,read=False)
        try:return _win_signature(h)
        finally:_close(h)
    if st.st_nlink!=1:
        deny("Only ordinary single-link files may be copied")
    return signature(st)

def fd_signature(fd):
    if os.name=="nt":
        return _win_signature(_ms.get_osfhandle(fd))
    actual=os.fstat(fd)
    if not stat.S_ISREG(actual.st_mode) or actual.st_nlink!=1:
        deny("Only ordinary single-link files may be copied")
    return signature(actual)

def file_open(p, expected=None):
    sig=file_signature(p)
    if expected is not None and sig!=expected:
        deny("Source changed during operation; stop all writers and retry in a new directory")
    if os.name=="nt":
        no_links(p)
        h=_win_open(p,read=True)
        try:
            # open_osfhandle transfers the Win32 HANDLE to the CRT descriptor.
            fd=_ms.open_osfhandle(h,os.O_RDONLY|os.O_BINARY|getattr(os,"O_NOINHERIT",0))
        except BaseException:
            _close(h)
            raise
    else:
        fd=os.open(p,os.O_RDONLY|getattr(os,"O_NOFOLLOW",0)|getattr(os,"O_BINARY",0))
    try:
        actual=fd_signature(fd)
        if actual!=sig:
            deny("Source file changed before reading")
        return os.fdopen(fd,"rb"),actual
    except BaseException:
        os.close(fd)
        raise

def read_json(p, limit=MAX_MANIFEST, *, private=True):
    if private: verify_private(p)
    f, sig = file_open(p)
    with f:
        raw = f.read(limit+1)
        if len(raw) > limit or fd_signature(f.fileno()) != sig:
            deny("Metadata too large or changed during reading")
    if file_signature(p)!=sig:deny("Metadata path changed after reading")
    def unique(pairs):
        result={}
        for key,value in pairs:
            if key in result:deny("Duplicate metadata key")
            result[key]=value
        return result
    return json.loads(raw.decode("utf-8"),object_pairs_hook=unique)

def new_file(p):
    no_links(p.parent)
    verify_private(p.parent, directory=True)
    f = os.fdopen(os.open(p,os.O_WRONLY|os.O_CREAT|os.O_EXCL|getattr(os,"O_BINARY",0),0o600),"wb")
    try:
        verify_private(p)
    except BaseException:
        f.close()
        raise
    return f

def write_json(p, value):
    raw = (json.dumps(value, ensure_ascii=False, indent=2)+"\n").encode("utf-8")
    if len(raw) > MAX_MANIFEST: deny("Snapshot metadata exceeds bound")
    with new_file(p) as f:
        f.write(raw)
        f.flush()
        os.fsync(f.fileno())

def safe_local_ref(root, v, *, missing_ok=False):
    rel = safe_rel(v)
    p = root.joinpath(*rel.parts)
    no_links(p)
    if missing_ok and not p.exists():
        return p
    verify_private(p)
    file_signature(p)
    return p

def gateway_metadata(root):
    cfg = read_json(root/"config.json", 1024*1024)
    if not isinstance(cfg, dict) or cfg.get("backend") not in ("standalone","demo","ha"):
        deny("Only standalone, demo and official HA gateway configs are supported; review legacy/external adapters separately")
    safe_local_ref(root, cfg.get("read_token_file"))
    if "control_token_file" in cfg or cfg.get("allow_writes") is True:
        safe_local_ref(root, cfg.get("control_token_file"), missing_ok=not cfg.get("allow_writes",False))
    if cfg.get("backend") == "ha":
        safe_local_ref(root, cfg.get("ha_token_file"), missing_ok=cfg.get("allow_writes") is not True)
    for entry in cfg.get("clients", []):
        safe_local_ref(root, entry["token_file"])
    for entry in cfg.get("devices", []):
        if "device_token_file" in entry:
            safe_local_ref(root, entry["device_token_file"])
    return cfg

def pinned(image):
    if not isinstance(image, str) or len(image)>300 or not IMAGE_RE.fullmatch(image):
        deny("Use an exact registry/image reference pinned by SHA-256 digest")
    return image

def official_ha_image(image):
    if not re.fullmatch(r"ghcr\.io/home-assistant/home-assistant:[0-9]{4}\.[0-9]{1,2}\.[0-9]{1,2}@sha256:[0-9a-f]{64}",pinned(image)):
        deny("HA Lite requires an explicitly versioned official HA Container digest")
    return image

def deployment_metadata(root):
    meta = read_json(root/"deployment.json",65536)
    if not isinstance(meta,dict) or set(meta)!={"schema","project","port","image","plugin_ref"} or meta["schema"]!=1 or not re.fullmatch(r"mhomebento-lite-[0-9a-f]{10}",meta["project"]) or type(meta["port"]) is not int or not 1024<=meta["port"]<=65535 or not re.fullmatch(r"[0-9a-f]{40}",meta["plugin_ref"]):
        deny("Expected dedicated HA Lite deployment metadata")
    official_ha_image(meta["image"])
    # Only the two advertised subtrees and generated files; reject unexpected root content.
    actual = {p.name for p in root.iterdir()}
    required = {"deployment.json","compose.yaml","config","gateway"}
    if not required <= actual or actual - (required|{".gitignore"}):
        deny("Unexpected content outside dedicated HA Lite deployment subtrees")
    for name in ("config","gateway"):
        local_directory(root/name)
    verify_private(root/"compose.yaml")
    gateway_metadata(root/"gateway")
    return meta

def validate_scope(p,kind):
    if kind=="gateway":
        gateway_metadata(p)
    elif kind=="ha-lite":
        deployment_metadata(p)
    else:
        deny("Unknown backup scope")

def scan(root,max_bytes):
    dirs=[]; files={}; total=0; case_seen=set()
    def walk(p, prefix=""):
        nonlocal total
        no_links(p)
        if not stat.S_ISDIR(p.lstat().st_mode):
            deny("Snapshot source must be a directory")
        for child in sorted(p.iterdir(),key=lambda c:c.name):
            rel=prefix+child.name
            safe_rel(rel)
            folded=unicodedata.normalize("NFC",rel).casefold()
            if folded in case_seen:deny("Case-colliding snapshot paths")
            case_seen.add(folded)
            if len(case_seen)>MAX_FILES:deny("Snapshot item count exceeds bound")
            st=child.lstat()
            if link_like(st):deny("Symbolic link or NTFS junction refused")
            if stat.S_ISDIR(st.st_mode):
                dirs.append(rel)
                walk(child,rel+"/")
            else:
                sig=file_signature(child)
                files[rel]=sig
                total+=sig[2]
                if total>max_bytes:deny("Snapshot size exceeds configured limit")
    walk(root)
    return dirs,files,total

def path_for(root,rel):
    return root.joinpath(*safe_rel(rel).parts)

def stream_digest(src, expected, dest=None):
    f,sig=file_open(src,expected)
    h=hashlib.sha256(); n=0
    with f:
        def stream(out=None):
            nonlocal n
            while True:
                chunk=f.read(1024*1024)
                if not chunk: break
                n+=len(chunk)
                if n>expected[2]:deny("Source grew during read")
                h.update(chunk)
                if out is not None:out.write(chunk)
            if n!=expected[2] or fd_signature(f.fileno())!=sig:
                deny("Source changed during read; stop all writers")
        if dest is None:stream()
        else:
            with new_file(dest) as out:
                stream(out)
                out.flush()
                os.fsync(out.fileno())
    if file_signature(src)!=sig:deny("Source changed after reading")
    return h.hexdigest()

def max_bytes(mib):
    if type(mib) is not int or not 1<=mib<=MAX_MIB:deny("Invalid size limit")
    return mib*1024*1024

def ensure_free_space(parent,total):
    if shutil.disk_usage(parent).free < total+MAX_MANIFEST+1024*1024:
        deny("Insufficient destination disk space including metadata headroom")

def overview(kind,dirs,files,total):
    return {"kind":kind,"directories":len(dirs),"files":len(files),"bytes":total,
            "credentials_included":True,"encrypted":False,"physical_appliance_verification":False}

def backup(source,destination,kind="gateway",*,stopped=False,apply=False,max_mib=1024):
    src=local_directory(source);dst=local_directory(destination,new=True);distinct(src,dst)
    validate_scope(src,kind)
    limit=max_bytes(max_mib)
    dirs,files,total=scan(src,limit)
    report=dict(overview(kind,dirs,files,total),preview_only=not apply,requires_all_writers_stopped=True,
                operator_attests_stopped=stopped,service_stop_verified=False)
    if not apply:return report
    if not stopped:deny("Stop gateway and any HA/container/database writers first; explicitly use --stopped")
    ensure_free_space(dst.parent,total)
    create_private(dst)
    data=dst/"data";create_private(data)
    for rel in dirs:create_private(path_for(data,rel))
    records={}
    for rel,sig in files.items():
        records[rel]={"size":sig[2],"sha256":stream_digest(path_for(src,rel),sig,path_for(data,rel))}
    if scan(src,limit)!=(dirs,files,total):deny("Source tree changed; new snapshot is incomplete")
    metadata={"schema":SCHEMA,"created_at":datetime.now(timezone.utc).isoformat(),
              "tool_version":VERSION,"kind":kind,"operator_attests_stopped":True,
              "directories":dirs,"files":records}
    write_json(dst/"manifest.json",metadata) # only final completed marker
    verify_snapshot(dst,max_mib=max_mib)
    return dict(report,integrity="verified_sha256",snapshot_complete=True,source_unchanged=True)

def verify_snapshot(snapshot,*,max_mib=1024):
    root=local_directory(snapshot)
    if {p.name for p in root.iterdir()}!={"manifest.json","data"}:
        deny("Incomplete or unexpected snapshot content")
    data=local_directory(root/"data")
    manifest=read_json(root/"manifest.json")
    if (not isinstance(manifest,dict) or set(manifest)!={"schema","created_at","tool_version","kind","operator_attests_stopped","directories","files"} or
        type(manifest["schema"]) is not int or manifest["schema"]!=SCHEMA or
        manifest["kind"] not in {"gateway","ha-lite"} or manifest["operator_attests_stopped"] is not True or
        not isinstance(manifest["directories"],list) or not isinstance(manifest["files"],dict)):
        deny("Unsupported or incomplete snapshot manifest")
    version_value(manifest["tool_version"])
    if not isinstance(manifest["created_at"],str):deny("Invalid snapshot timestamp")
    dirs,files,total=scan(data,max_bytes(max_mib))
    if dirs!=manifest["directories"] or set(files)!=set(manifest["files"]):
        deny("Snapshot directory/file set mismatch")
    for rel in dirs:verify_private(path_for(data,rel),directory=True)
    for rel,sig in files.items():
        p=path_for(data,rel);verify_private(p)
        row=manifest["files"][rel]
        if (not isinstance(row,dict) or set(row)!={"size","sha256"} or
            type(row["size"]) is not int or row["size"]!=sig[2] or
            not isinstance(row["sha256"],str) or not re.fullmatch(r"[0-9a-f]{64}",row["sha256"]) or
            stream_digest(p,sig)!=row["sha256"]):
            deny("Snapshot file integrity failure")
    validate_scope(data,manifest["kind"])
    return root,manifest,dirs,files,total

def verify(snapshot,*,max_mib=1024):
    _,m,dirs,files,total=verify_snapshot(snapshot,max_mib=max_mib)
    return dict(overview(m["kind"],dirs,files,total),integrity="verified_sha256",tool_version=m["tool_version"],
                database_consistency_verified=False,authenticity_verified=False)

def restore(snapshot,destination,*,apply=False,max_mib=1024):
    src,m,dirs,files,total=verify_snapshot(snapshot,max_mib=max_mib)
    dst=local_directory(destination,new=True);distinct(src,dst)
    report=dict(overview(m["kind"],dirs,files,total),preview_only=not apply,integrity="verified_sha256",
                overwrites=False,starts_services=False,credential_revocation_required_review=True)
    if not apply:return report
    ensure_free_space(dst.parent,total)
    create_private(dst)
    for rel in dirs:create_private(path_for(dst,rel))
    for rel,sig in files.items():
        if stream_digest(path_for(src/"data",rel),sig,path_for(dst,rel))!=m["files"][rel]["sha256"]:
            deny("Snapshot changed during restoration; do not start the partial output")
    new_dirs,new_files,new_total=scan(dst,max_bytes(max_mib))
    if new_dirs!=dirs or set(new_files)!=set(files) or new_total!=total:
        deny("Restoration file set mismatch")
    for rel,sig in new_files.items():
        if stream_digest(path_for(dst,rel),sig)!=m["files"][rel]["sha256"]:deny("Restoration integrity failure")
    validate_scope(dst,m["kind"])
    return dict(report,restored=True,new_directory_only=True,manual_review_required_before_start=True)

def version_value(s):
    if not isinstance(s,str) or not VERSION_RE.fullmatch(s):deny("Use an explicit numeric major.minor.patch version")
    return tuple(int(x) for x in s.split("."))

def candidate_version(p):
    root=local_directory(p,private=False)
    f,_=file_open(root/"mhomebento.py")
    with f:
        raw=f.read(1024*1024+1)
    if len(raw)>1024*1024:deny("Candidate entry point too large")
    tree=ast.parse(raw.decode("utf-8"))
    vals=[node.value.value for node in tree.body if isinstance(node,ast.Assign) and any(isinstance(t,ast.Name) and t.id=="VERSION" for t in node.targets) and isinstance(node.value,ast.Constant)]
    if len(vals)!=1:deny("Candidate version not a static literal")
    version_value(vals[0])
    return vals[0]

def upgrade_plan(kind,current,target,snapshot,*,candidate=None,current_image=None,target_image=None,max_mib=1024):
    old,new=version_value(current),version_value(target)
    if new<=old:deny("Upgrade plan requires a newer version; rollback uses verified snapshot restoration")
    root,m,dirs,files,total=verify_snapshot(snapshot,max_mib=max_mib)
    if m["kind"]!=("ha-lite" if kind=="ha-lite" else "gateway"):
        deny("Backup scope does not match deployment kind")
    if kind=="native":
        if candidate is None or candidate_version(candidate)!=target or current_image or target_image:
            deny("Native plan requires a trusted candidate source with matching static version and no image flags")
        steps=["Retain running code and reviewed private config; do not overwrite either",
               "Review trusted release and stage new native code with install --code-only",
               "Run candidate's check against restored copy of config; review any schema change",
               "Stop old service, review read-only permissions, manually start new code against reviewed restored config",
               "Check local MCP read-only role/version and compare known enrolled directory; retain previous code+backup for rollback"]
    elif kind in {"container","ha-lite"}:
        if candidate is not None:deny("Container plans use exact approved image references")
        p=pinned if kind=="container" else official_ha_image
        p(current_image);p(target_image)
        if current_image==target_image or current_image.split("@")[1]==target_image.split("@")[1]:
            deny("Upgrade requires distinct image digests")
        # Keep upgrade on the same image repository and bind version labels explicitly.
        def image_repo_tag(image):
            ref=image.split("@")[0]
            tag=ref.rsplit(":",1)[-1] if ":" in ref.rsplit("/",1)[-1] else None
            return (ref.rsplit(":",1)[0] if tag else ref),tag
        old_repo,old_tag=image_repo_tag(current_image)
        new_repo,new_tag=image_repo_tag(target_image)
        if old_repo!=new_repo or old_tag not in {current,"v"+current} or new_tag not in {target,"v"+target}:
            deny("Upgrade must retain the reviewed image repository and explicit matching version tags")
        if kind=="ha-lite":
            meta=deployment_metadata(root/"data")
            if meta["image"]!=current_image or any(image.split("@")[0].rsplit(":",1)[-1]!=version for image,version in ((current_image,current),(target_image,target))):
                deny("HA Lite version/image must match verified backup metadata and explicit tags")
        steps=["Review official release notes and image digest provenance; record old and new versions",
               "Keep existing image and stopped backup; never downgrade a migrated HA database in place",
               "Restore verified snapshot to a new private directory; review compose and config (no automated rewrite)",
               "For HA Lite, review Xiaomi Home plugin compatibility for target release; preserve exact plugin revision until explicitly reviewed",
               "Stage Compose against reviewed pinned target image, validate config manually; explicitly start only the staged deployment",
               "Validate local read-only MCP/HA health; stop failed staged deployment and restart prior image with prior untouched data if necessary"]
    else:deny("Unknown deployment kind")
    report={"kind":kind,"current_version":current,"target_version":target,
            "snapshot_integrity":"verified_sha256","plan_only":True,
            "no_upgrade_or_rollback_executed":True,"no_image_download_or_start":True,
            "release_provenance_or_compatibility_verified":False,"steps":steps}
    if kind in {"container","ha-lite"}:report.update(current_image=current_image,target_image=target_image)
    return report

def check_config(directory):
    root=local_directory(directory);cfg=gateway_metadata(root)
    if cfg["backend"]=="ha" and not safe_local_ref(root,cfg["ha_token_file"],missing_ok=True).exists():
        return {"backend":"ha","status":"pending_local_HA_token","configuration_verified":False,"physical_appliance_verification":False}
    # Constructors for these explicit backends do not call upstream services.
    Gateway(cfg,root)
    return {"backend":cfg["backend"],"status":"local_configuration_valid","configuration_verified":True,
            "physical_appliance_verification":False,"service_running_verified":False}

def check_live(directory,port,expected_version):
    root=local_directory(directory);cfg=gateway_metadata(root)
    if type(port) is not int or not 1024<=port<=65535:deny("Choose a loopback port in 1024–65535")
    version_value(expected_version)
    token=safe_local_ref(root,cfg["read_token_file"])
    client=ReadLink(f"http://127.0.0.1:{port}/mcp",token)
    report=client.check()
    g=report["gateway"]
    if g.get("version")!=expected_version or g.get("backend")!=cfg["backend"]:
        deny("Local running version/backend does not match expectation")
    return {"status":"loopback_mcp_read_only_verified","backend":g["backend"],"version":g["version"],
            "physical_appliance_verification":False,"service_autostart_verified":False,
            "upstream_directory_verified":False,"writes":False}

def main(argv=None):
    p=argparse.ArgumentParser(description=__doc__)
    sub=p.add_subparsers(dest="command",required=True)
    b=sub.add_parser("backup")
    b.add_argument("--source",type=Path,required=True);b.add_argument("--destination",type=Path,required=True)
    b.add_argument("--kind",choices=["gateway","ha-lite"],default="gateway")
    b.add_argument("--stopped",action="store_true");b.add_argument("--apply",action="store_true")
    v=sub.add_parser("verify");v.add_argument("--snapshot",type=Path,required=True)
    r=sub.add_parser("restore");r.add_argument("--snapshot",type=Path,required=True);r.add_argument("--destination",type=Path,required=True);r.add_argument("--apply",action="store_true")
    u=sub.add_parser("upgrade-plan");u.add_argument("--kind",choices=["native","container","ha-lite"],required=True)
    u.add_argument("--current-version",required=True);u.add_argument("--target-version",required=True)
    u.add_argument("--snapshot",type=Path,required=True);u.add_argument("--candidate",type=Path)
    u.add_argument("--current-image");u.add_argument("--target-image")
    c=sub.add_parser("check-config");c.add_argument("--dir",type=Path,required=True)
    h=sub.add_parser("check-live");h.add_argument("--dir",type=Path,required=True);h.add_argument("--port",type=int,default=9271);h.add_argument("--expect-version",default=VERSION)
    for parser in (b,v,r,u):parser.add_argument("--max-mib",type=int,default=1024)
    a=p.parse_args(argv)
    try:
        if a.command=="backup":report=backup(a.source,a.destination,a.kind,stopped=a.stopped,apply=a.apply,max_mib=a.max_mib)
        elif a.command=="verify":report=verify(a.snapshot,max_mib=a.max_mib)
        elif a.command=="restore":report=restore(a.snapshot,a.destination,apply=a.apply,max_mib=a.max_mib)
        elif a.command=="upgrade-plan":report=upgrade_plan(a.kind,a.current_version,a.target_version,a.snapshot,candidate=a.candidate,current_image=a.current_image,target_image=a.target_image,max_mib=a.max_mib)
        elif a.command=="check-config":report=check_config(a.dir)
        else:report=check_live(a.dir,a.port,a.expect_version)
        print(json.dumps(report,ensure_ascii=False,indent=2))
        return 0
    except (MaintenanceError,PrivateFileError,LinkError,Rejected,OSError,ValueError,KeyError,TypeError,AttributeError,SyntaxError,RecursionError) as e:
        # Never print raw configuration values, paths, identifiers, tokens or tracebacks.
        msg=str(e) if isinstance(e,MaintenanceError) else "Local validation or I/O failed"
        print("❌ "+msg+"; no service was changed. If applying, inspect any partial NEW destination privately.",file=sys.stderr)
        return 1

if __name__=="__main__":sys.exit(main())
