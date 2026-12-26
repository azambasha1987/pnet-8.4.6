#!/usr/bin/env python3
"""
PNETLab 8.4.6 Comprehensive Lab Sanitizer, Optimizer & Configuration Engine
Maintained in Azam/Patches/ for PNETLab 8.4.6 personal lab environments.
"""

import argparse
import base64
import glob
import hashlib
import importlib.util
import json
import os
import re
import shlex
import shutil
import sys
import tempfile
import time
import uuid
import xml.etree.ElementTree as ET

try:
    import fcntl
except ImportError:
    fcntl = None

VIRTIO_CAPABLE_TEMPLATES = {
    "csr1000v", "csr1000vng", "c8000v", "c8000vcm", "catc8k", "catc1k",
    "catalyst8000v", "csr8000v", "isrv", "c9800cl",
    "catmanager", "catcontrol", "catvalid", "catvedge",
    "vtmgmt", "vtsmart", "vtbond", "vtedge",
    "veloedge", "velogw", "veloorch",
    "versafvnf", "versaana", "versadir",
    "silveredge", "silverorch", "128t",
    "cat9kv", "cat9kvq200", "cat9kvuadp", "ise",
    "cvap", "cwificlient", "wificlient", "wifiap", "wifista",
    "xrv", "veos", "vsrx", "vsrxng", "bigip", "cpsg", "fortinet", "paloalto",
    "vmx", "vqfxre", "linux", "ostinato", "pfsense", "vyos",
}

VMXNET3_TO_VIRTIO_TEMPLATES = {
    "c8000v", "c8000vcm", "catc8k", "catc1k",
    "catalyst8000v", "csr8000v", "csr1000vng", "isrv", "c9800cl",
}

UNSET_NIC_TO_VIRTIO_TEMPLATES = {"ise", "catvedge", "vtedge", "128t"}

# vios / viosl2 / winserver must NEVER use virtio-net-pci — IOSv kernel and
# Windows Server 2012 R2 ADCS golden image lack a bound NetKVM virtio NIC driver.
# Any lab previously processed with an older sanitizer that injected
# virtio-net-pci is healed back to e1000 unconditionally.
VIOS_NIC_TEMPLATES = {"vios", "viosl2", "winserver"}
CAT8K_MIN_RAM_TEMPLATES = {"catc8k", "c8000v", "c8000vcm", "catalyst8000v"}
UNTHROTTLE_MANAGER_TEMPLATES = {"catmanager", "c9800cl", "cat9kv", "cat9kvuadp", "cat9kvq200", "ise", "nxosv9k", "vsrxng", "fmc7", "ftd7", "xrv9k"}
WLC_WIFI_CPU_TEMPLATES = {"c9800cl", "vwlc", "cvap", "cvapvw", "cwificlient", "wificlient", "wifiap", "wifista", "cat9kv", "cat9kvuadp", "cat9kvq200"}

# Cache schema version: bump whenever sanitize_unl_file gains new in-place heals
# (v16: FortiGate/PaloAlto virtio, PaloAlto 6144/2, XRv9k 24+ 20480/cpulimit=0, catvalid/catcontrol 1024/1).
SANITIZER_VERSION = 16

LOCK_FILE = "/run/lock/pnet-lab-sanitizer.lock"
CACHE_FILE = "/var/cache/pnetlab/sanitizer_cache.json"
FALLBACK_CACHE = "/run/pnet-lab-sanitizer/sanitizer_cache.json"
BACKUP_ROOT = "/var/backups/pnetlab/labs"
GRAPHICAL_CONSOLES = ("vnc", "spice", "rdp")
GRAPHICAL_TEMPLATES = {"win", "win10", "win11", "winserver", "cwificlient", "wificlient", "silverorch", "versadir"}
_TEMPLATE_CONSOLE_CACHE = {}


def _get_template_console(template):
    """Resolve default console type from template YAML when node XML omits console."""
    tl = (template or "").strip().lower()
    if not tl:
        return "telnet"
    if tl in _TEMPLATE_CONSOLE_CACHE:
        return _TEMPLATE_CONSOLE_CACHE[tl]
    for arch in ("intel", "amd"):
        tp = f"/opt/unetlab/html/templates/{arch}/{tl}.yml"
        if os.path.isfile(tp):
            try:
                with open(tp, "r", encoding="utf-8", errors="ignore") as f:
                    m = re.search(r"(?m)^\s*console:\s*[\"']?([a-z0-9_-]+)", f.read(), re.IGNORECASE)
                if m:
                    val = m.group(1).lower()
                    _TEMPLATE_CONSOLE_CACHE[tl] = val
                    return val
            except OSError:
                pass
    val = "vnc" if (tl in GRAPHICAL_TEMPLATES or tl.startswith("win")) else "telnet"
    _TEMPLATE_CONSOLE_CACHE[tl] = val
    return val


def _load_vios_normalizer():
    """Load ensure_vios_no_shutdown from sibling module or installed helper."""
    here = os.path.dirname(os.path.abspath(__file__))
    for cand in (
        os.path.join(here, "vios_config_normalizer.py"),
        "/usr/local/bin/pnet-vios-config-normalize.py",
        "/usr/local/lib/pnet-azam-patches/scripts/vios_config_normalizer.py",
    ):
        if os.path.isfile(cand):
            spec = importlib.util.spec_from_file_location("pnet_vios_norm", cand)
            if spec and spec.loader:
                mod = importlib.util.module_from_spec(spec)
                spec.loader.exec_module(mod)
                return getattr(mod, "ensure_vios_no_shutdown", None)
    return None


_ENSURE_VIOS_NO_SHUT = _load_vios_normalizer()


def _normalize_b64_vios_config(b64_val):
    """Decode base64 IOSv config, inject missing `no shutdown`, return (b64, changed)."""
    if not b64_val or _ENSURE_VIOS_NO_SHUT is None:
        return b64_val, False
    raw_b64 = b64_val.strip()
    if not raw_b64:
        return b64_val, False
    try:
        decoded = base64.b64decode(raw_b64).decode("utf-8", errors="ignore")
    except Exception:
        return b64_val, False
    updated = _ENSURE_VIOS_NO_SHUT(decoded)
    if updated == decoded:
        return b64_val, False
    return base64.b64encode(updated.encode("utf-8")).decode("ascii"), True


_IOL_CUSTOM_VLAN_RE = re.compile(r"(?mi)^([ \t]*vlan[ \t]+(?!(?:1[ \t]*$|internal\b|allocation\b))\d+(?:[-, \t]+\d+)*[ \t]*)$")
_IOL_VTP_MODE_RE = re.compile(r"(?mi)^\s*vtp\s+mode\s+")
_IOL_SWITCHPORT_RE = re.compile(r"(?mi)^\s*switchport\b")


def ensure_iol_l2_vtp_transparent(cfg_text, image_name="", template_name=""):
    """Ensure IOL L2 startup configs defining custom VLANs preserve them across wipe via VTP transparent."""
    if not cfg_text:
        return cfg_text
    is_l2 = (
        "l2" in (image_name or "").lower()
        or "l2" in (template_name or "").lower()
        or bool(_IOL_SWITCHPORT_RE.search(cfg_text))
    )
    if not is_l2:
        return cfg_text
    if _IOL_VTP_MODE_RE.search(cfg_text):
        return cfg_text
    m_vlan = _IOL_CUSTOM_VLAN_RE.search(cfg_text)
    if not m_vlan:
        return cfg_text
    idx = m_vlan.start()
    line_ending = "\r\n" if "\r\n" in cfg_text else "\n"
    prefix = cfg_text[:idx]
    if prefix and not prefix.endswith(("\n", "\r")):
        prefix += line_ending
    return prefix + f"vtp mode transparent{line_ending}!{line_ending}" + cfg_text[idx:]


def _normalize_b64_iol_l2_config(b64_val, image_name="", template_name=""):
    """Decode base64 IOL startup config and inject `vtp mode transparent` if needed."""
    if not b64_val:
        return b64_val, False
    raw_b64 = b64_val.strip()
    if not raw_b64:
        return b64_val, False
    try:
        decoded = base64.b64decode(raw_b64).decode("utf-8", errors="ignore")
    except Exception:
        return b64_val, False
    updated = ensure_iol_l2_vtp_transparent(decoded, image_name=image_name, template_name=template_name)
    if updated == decoded:
        return b64_val, False
    return base64.b64encode(updated.encode("utf-8")).decode("ascii"), True


def _cleanup_stale_lab_locks(labs_root, dry_run=False, min_age_sec=300):
    """Remove unlocked stale zero-byte *.lock.flock debris left by pnetlab-webd."""
    if not labs_root or not os.path.isdir(labs_root):
        return 0
    removed = 0
    now = time.time()
    for root_dir, _, files in os.walk(labs_root):
        for fname in files:
            if not fname.endswith(".lock.flock"):
                continue
            fpath = os.path.join(root_dir, fname)
            try:
                st = os.lstat(fpath)
                if os.path.islink(fpath) or st.st_size != 0 or (now - st.st_mtime) < min_age_sec:
                    continue
            except OSError:
                continue
            fp = None
            try:
                fp = open(fpath, "r+")
                if fcntl is not None:
                    try:
                        fcntl.flock(fp.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
                    except BlockingIOError:
                        continue
                if not dry_run:
                    os.unlink(fpath)
                removed += 1
            except OSError:
                pass
            finally:
                if fp is not None:
                    try:
                        if fcntl is not None:
                            fcntl.flock(fp.fileno(), fcntl.LOCK_UN)
                    except OSError:
                        pass
                    try:
                        fp.close()
                    except OSError:
                        pass
    return removed


_XML_CTRL_RE = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f]")


def _strip_xml_ctrl(raw):
    """Strip invalid XML 1.0 control characters cleanly."""
    return _XML_CTRL_RE.sub("", raw)


def _needs_vios_nic_reverse_heal(node):
    """Return True if node is a QEMU vios/viosl2 node still set to virtio-net-pci."""
    return (
        (node.get("type") or "").lower() == "qemu"
        and (node.get("template") or "").lower() in VIOS_NIC_TEMPLATES
        and (node.get("qemu_nic") or "").strip().lower() == "virtio-net-pci"
    )


def _config_state_sig(unl_path):
    cfg_dir = os.path.join(os.path.dirname(unl_path), "configs")
    if not os.path.isdir(cfg_dir):
        return ""
    try:
        entries = []
        for fn in sorted(os.listdir(cfg_dir)):
            if fn.endswith(".cfg"):
                fp = os.path.join(cfg_dir, fn)
                try:
                    st = os.stat(fp)
                    entries.append(f"{fn}:{st.st_mtime_ns}:{st.st_size}")
                except OSError:
                    pass
        return hashlib.sha256("|".join(entries).encode("utf-8")).hexdigest()[:16]
    except Exception:
        return "err"


def _backup_unl_file(unl_path, backup_root=BACKUP_ROOT):
    if not backup_root:
        return
    try:
        os.makedirs(backup_root, exist_ok=True)
        abs_u = os.path.abspath(unl_path)
        if abs_u.startswith("/opt/unetlab/labs/"):
            rel = os.path.relpath(abs_u, "/opt/unetlab/labs")
        else:
            rel = hashlib.sha256(abs_u.encode("utf-8")).hexdigest()[:12] + "_" + os.path.basename(abs_u)
        dest = os.path.join(backup_root, rel + ".orig")
        if not os.path.exists(dest):
            os.makedirs(os.path.dirname(dest), exist_ok=True)
            shutil.copy2(unl_path, dest)
    except Exception:
        pass


def get_cache_path(cache_file=None):
    if cache_file:
        cdir = os.path.dirname(os.path.abspath(cache_file))
        os.makedirs(cdir, mode=0o750, exist_ok=True)
        return cache_file
    try:
        cdir = os.path.dirname(CACHE_FILE)
        os.makedirs(cdir, mode=0o755, exist_ok=True)
        return CACHE_FILE
    except Exception:
        cdir = os.path.dirname(FALLBACK_CACHE)
        os.makedirs(cdir, mode=0o750, exist_ok=True)
        return FALLBACK_CACHE


def load_cache(cache_file=None):
    cpath = get_cache_path(cache_file)
    if os.path.isfile(cpath):
        try:
            with open(cpath, "r", encoding="utf-8") as f:
                data = json.load(f)
                return data if isinstance(data, dict) else {}
        except Exception:
            return {}
    return {}


def save_cache(cache, cache_file=None):
    tmp_path = None
    try:
        cpath = get_cache_path(cache_file)
        cdir = os.path.dirname(cpath)
        with tempfile.NamedTemporaryFile("w", encoding="utf-8", dir=cdir, prefix=".cache.", suffix=".tmp", delete=False) as tf:
            tmp_path = tf.name
            json.dump(cache, tf)
        os.chmod(tmp_path, 0o640)
        os.replace(tmp_path, cpath)
        tmp_path = None
    except Exception:
        pass
    finally:
        if tmp_path and os.path.exists(tmp_path):
            try:
                os.remove(tmp_path)
            except Exception:
                pass


def _get_db_placements(lab_uuid, db_path="/var/lib/pnetlab/db/pnetlab.db"):
    """Read cluster_placements for lab_uuid from read-only SQLite DB (Master only)."""
    if not lab_uuid or not os.path.isfile(db_path):
        return {}
    try:
        import sqlite3
        conn = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True, timeout=1.0)
        try:
            rows = conn.execute(
                "SELECT placement_nid, placement_host FROM cluster_placements WHERE placement_lab = ?",
                (lab_uuid,),
            ).fetchall()
            return {str(nid): int(host) for nid, host in rows if host is not None and int(host) > 0}
        finally:
            conn.close()
    except Exception as e:
        print(f"[!] Warning reading DB placements for {lab_uuid}: {e}", file=sys.stderr)
        return {}


def _has_open_files_under(dir_path):
    """Return True if any live process holds an open fd or cwd inside dir_path."""
    abs_dir = os.path.realpath(dir_path).rstrip(os.sep) + os.sep
    for pid_dir in glob.glob("/proc/[0-9]*"):
        try:
            cwd = os.readlink(os.path.join(pid_dir, "cwd"))
            if cwd == abs_dir.rstrip(os.sep) or cwd.startswith(abs_dir):
                return True
        except OSError:
            pass
        for fd_link in glob.glob(os.path.join(pid_dir, "fd", "*")):
            try:
                tgt = os.readlink(fd_link)
                if tgt == abs_dir.rstrip(os.sep) or tgt.startswith(abs_dir):
                    return True
            except OSError:
                pass
    return False


def _cleanup_stale_master_placement_dirs(
    db_path="/var/lib/pnetlab/db/pnetlab.db",
    tmp_root="/opt/unetlab/tmp",
    role_conf="/etc/pnetlab/role.conf",
    dry_run=False,
):
    """Remove leftover stopped /opt/unetlab/tmp/<lab_session>/<node_session> dirs on Master for Satellite-placed nodes (Bug 15)."""
    if os.path.isfile(role_conf):
        try:
            with open(role_conf, "r", encoding="utf-8", errors="ignore") as rf:
                if re.search(r"(?im)^[ \t]*role[ \t]*=[ \t]*satellite\b", rf.read()):
                    return 0
        except OSError:
            pass
    if not os.path.isfile(db_path) or not os.path.isdir(tmp_root):
        return 0
    removed = 0
    try:
        import sqlite3
        conn = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True, timeout=1.0)
        try:
            rows = conn.execute(
                "SELECT ns.node_session_lab, ns.node_session_id "
                "FROM node_sessions ns "
                "JOIN lab_sessions ls ON ls.lab_session_id = ns.node_session_lab "
                "JOIN cluster_placements cp ON cp.placement_lab = ls.lab_session_lid AND cp.placement_nid = ns.node_session_nid "
                "WHERE cp.placement_host > 1 "
                "AND COALESCE(ns.node_session_host, 0) > 1 "
                "AND COALESCE(ns.node_session_running, 0) = 0"
            ).fetchall()
        finally:
            conn.close()
    except Exception as e:
        print(f"[!] Warning reading stale placement dirs from DB: {e}", file=sys.stderr)
        return 0

    for lab_sid, node_sid in rows:
        if lab_sid is None or node_sid is None:
            continue
        cand = os.path.join(tmp_root, str(int(lab_sid)), str(int(node_sid)))
        if os.path.islink(cand) or not os.path.isdir(cand):
            continue
        if _has_open_files_under(cand):
            continue
        try:
            if not dry_run:
                shutil.rmtree(cand)
            removed += 1
        except OSError:
            pass
    return removed


def normalize_name(s):
    if not s:
        return ""
    return re.sub(r"[^a-zA-Z0-9]", "", s).lower()


def match_node_to_cfg(node_id, node_name, cfg_map):
    norm_name = normalize_name(node_name)
    if norm_name in cfg_map:
        return cfg_map[norm_name]
    if f"id_{node_id}_{norm_name}" in cfg_map:
        return cfg_map[f"id_{node_id}_{norm_name}"]
    if f"id_{node_id}" in cfg_map:
        return cfg_map[f"id_{node_id}"]
    if normalize_name(f"node{node_id}") in cfg_map:
        return cfg_map[normalize_name(f"node{node_id}")]
    return None


class _LabBusyError(Exception):
    """Raised when a lab .lock.flock is held by an active PNetLab/webd operation."""


def _acquire_lab_flock(unl_path, retries=4, delay=0.05):
    """Non-blocking bounded .lock.flock acquisition so sanitizer never stalls pnetlab-webd."""
    if fcntl is None:
        return None
    flock_path = f"{unl_path}.lock.flock"
    fp = None
    try:
        fp = open(flock_path, "a+")
        if os.name == "posix" and os.geteuid() == 0:
            try:
                import grp, pwd
                os.chown(flock_path, pwd.getpwnam("www-data").pw_uid, grp.getgrnam("www-data").gr_gid)
                os.chmod(flock_path, 0o664)
            except Exception:
                pass
        for attempt in range(max(1, retries)):
            try:
                fcntl.flock(fp.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
                return fp
            except BlockingIOError:
                if attempt + 1 < retries:
                    time.sleep(delay)
        fp.close()
        raise _LabBusyError(f"Busy lock on {flock_path}")
    except _LabBusyError:
        raise
    except OSError:
        if fp is not None:
            try:
                fp.close()
            except OSError:
                pass
        return None


def sanitize_unl_file(unl_path, upgrade_nic=True, backup_root=BACKUP_ROOT):
    lab_flock = None
    tmp_path = None
    try:
        orig_st = os.stat(unl_path)
        with open(unl_path, "r", encoding="utf-8", errors="ignore") as f:
            raw_content = f.read()

        # Defer acquiring .lock.flock until we confirm the file actually requires an in-place rewrite.
        clean_content = _strip_xml_ctrl(raw_content)
        modified = False
        changes_in_file = 0

        if clean_content != raw_content:
            modified = True
            changes_in_file += 1

        try:
            root = ET.fromstring(clean_content)
            tree = ET.ElementTree(root)
        except Exception as e:
            print(f"[!] Error parsing XML {unl_path}: {e}")
            return False

        UUID_REGEX = re.compile(r"^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$", re.I)
        lab_id = root.get("id", "")
        if not lab_id or not UUID_REGEX.match(lab_id):
            try:
                rel_path = os.path.relpath(unl_path, "/opt/unetlab/labs").replace("\\", "/")
            except ValueError:
                rel_path = os.path.abspath(unl_path).replace("\\", "/")
            new_uuid = str(uuid.uuid5(uuid.NAMESPACE_URL, rel_path))
            root.set("id", new_uuid)
            modified = True
            changes_in_file += 1

        nodes = root.findall(".//node")
        if not nodes and not modified:
            return False

        db_placements = _get_db_placements(root.get("id") or "")
        vios_node_ids = set()
        iol_nodes_meta = {}
        for node in nodes:
            node_id = node.get("id", "?")
            template = (node.get("template") or "").lower()
            ntype = (node.get("type") or "").lower()

            db_host = db_placements.get((node_id or "").strip())
            if db_host and (node.get("cluster_host") or "0").strip() in ("", "0"):
                node.set("cluster_host", str(db_host))
                modified = True
                changes_in_file += 1

            if ntype == "iol":
                if (node.get("ram") or "").strip() == "1024":
                    node.set("ram", "512")
                    modified = True
                    changes_in_file += 1
                iol_nodes_meta[(node_id or "").strip()] = (
                    (node.get("image") or "").lower(),
                    template,
                )
                continue

            if ntype != "qemu":
                continue

            if template in CAT8K_MIN_RAM_TEMPLATES:
                try:
                    ram_n = int((node.get("ram") or "0").strip() or "0")
                    if 0 < ram_n < 4096:
                        node.set("ram", "4096")
                        modified = True
                        changes_in_file += 1
                except ValueError:
                    pass

            if template in UNTHROTTLE_MANAGER_TEMPLATES:
                if (node.get("cpulimit") or "1").strip() != "0":
                    node.set("cpulimit", "0")
                    modified = True
                    changes_in_file += 1

            if template == "ise":
                try:
                    cpu_n = int((node.get("cpu") or "0").strip() or "0")
                    if 0 < cpu_n < 4:
                        node.set("cpu", "4")
                        modified = True
                        changes_in_file += 1
                except ValueError:
                    pass
                try:
                    ram_n = int((node.get("ram") or "0").strip() or "0")
                    if 0 < ram_n < 16384:
                        node.set("ram", "16384")
                        modified = True
                        changes_in_file += 1
                except ValueError:
                    pass

            if template == "c9800cl":
                if (node.get("ram") or "").strip() == "8192":
                    node.set("ram", "4096")
                    modified = True
                    changes_in_file += 1
                if (node.get("cpu") or "").strip() == "4":
                    node.set("cpu", "2")
                    modified = True
                    changes_in_file += 1
            elif template in ("cvap", "cvapvw"):
                if (node.get("ram") or "").strip() == "2048":
                    node.set("ram", "1536")
                    modified = True
                    changes_in_file += 1
                if (node.get("cpu") or "").strip() == "2":
                    node.set("cpu", "1")
                    modified = True
                    changes_in_file += 1
            elif template in ("cwificlient", "wificlient"):
                if (node.get("ram") or "").strip() == "3072":
                    node.set("ram", "2048")
                    modified = True
                    changes_in_file += 1
                if (node.get("cpu") or "").strip() == "2":
                    node.set("cpu", "1")
                    modified = True
                    changes_in_file += 1
            elif template == "cpsg":
                if (node.get("ram") or "").strip() == "6144":
                    node.set("ram", "4096")
                    modified = True
                    changes_in_file += 1
                if (node.get("cpu") or "").strip() == "4":
                    node.set("cpu", "2")
                    modified = True
                    changes_in_file += 1
            elif template == "bigip":
                if (node.get("ram") or "").strip() == "4096":
                    node.set("ram", "2048")
                    modified = True
                    changes_in_file += 1
                if (node.get("cpu") or "").strip() == "2":
                    node.set("cpu", "1")
                    modified = True
                    changes_in_file += 1
            elif template == "nxosv9k":
                if (node.get("ram") or "").strip() == "5120":
                    node.set("ram", "6144")
                    modified = True
                    changes_in_file += 1
            elif template == "paloalto":
                if (node.get("ram") or "").strip() == "8192":
                    node.set("ram", "6144")
                    modified = True
                    changes_in_file += 1
                if (node.get("cpu") or "").strip() == "4":
                    node.set("cpu", "2")
                    modified = True
                    changes_in_file += 1
            elif template == "fortinet":
                img_lc = (node.get("image") or "").lower()
                if "faz" in img_lc or "fortianalyzer" in img_lc:
                    try:
                        ram_n = int((node.get("ram") or "0").strip() or "0")
                        if 0 < ram_n < 4096:
                            node.set("ram", "4096")
                            modified = True
                            changes_in_file += 1
                    except ValueError:
                        pass
                    try:
                        cpu_n = int((node.get("cpu") or "0").strip() or "0")
                        if 0 < cpu_n < 2:
                            node.set("cpu", "2")
                            modified = True
                            changes_in_file += 1
                    except ValueError:
                        pass
            elif template == "xrv9k":
                img_lc = (node.get("image") or "").lower()
                if re.search(r"xrv9k[-_]?2[4-9]\.", img_lc):
                    try:
                        ram_n = int((node.get("ram") or "0").strip() or "0")
                        if 0 < ram_n < 20480:
                            node.set("ram", "20480")
                            modified = True
                            changes_in_file += 1
                    except ValueError:
                        pass
            elif template in ("catvalid", "catcontrol"):
                if (node.get("ram") or "").strip() == "2048":
                    node.set("ram", "1024")
                    modified = True
                    changes_in_file += 1
                if (node.get("cpu") or "").strip() == "2":
                    node.set("cpu", "1")
                    modified = True
                    changes_in_file += 1

            if template in VIOS_NIC_TEMPLATES:
                try:
                    eth_n = int((node.get("ethernet") or "0").strip() or "0")
                    ram_n = int((node.get("ram") or "0").strip() or "0")
                    if eth_n >= 9 and 0 < ram_n < 768:
                        node.set("ram", "768")
                        modified = True
                        changes_in_file += 1
                except ValueError:
                    pass

            if template == "vios":
                vios_node_ids.add(node_id.strip())
                cfg_data = node.get("config_data")
                if cfg_data:
                    new_b64, cfg_changed = _normalize_b64_vios_config(cfg_data)
                    if cfg_changed:
                        node.set("config_data", new_b64)
                        modified = True
                        changes_in_file += 1

            if upgrade_nic and template in VIRTIO_CAPABLE_TEMPLATES:
                cur_nic = (node.get("qemu_nic") or "").strip().lower()
                if (
                    cur_nic == "e1000"
                    or (cur_nic == "vmxnet3" and template in VMXNET3_TO_VIRTIO_TEMPLATES)
                    or (cur_nic == "" and template in UNSET_NIC_TO_VIRTIO_TEMPLATES)
                ):
                    node.set("qemu_nic", "virtio-net-pci")
                    modified = True
                    changes_in_file += 1

            # Reverse-heal: vios/viosl2/winserver must use e1000, not virtio-net-pci.
            # Runs unconditionally so cached labs are force-corrected on scan.
            if _needs_vios_nic_reverse_heal(node):
                node.set("qemu_nic", "e1000")
                modified = True
                changes_in_file += 1

            opts = node.get("qemu_options") or ""
            raw_console = (node.get("console") or "").strip().lower()
            console = raw_console or _get_template_console(template)
            is_graphical = console in GRAPHICAL_CONSOLES

            new_opts = opts
            if is_graphical and template.startswith("win"):
                if "-vga none" in new_opts and "-nographic" in new_opts:
                    new_opts = re.sub(r"-vga\s+none", "-vga qxl", new_opts)
                    new_opts = re.sub(r"(?:^|\s)-nographic(?=\s|$)", " ", new_opts).strip()
                elif "-vga std" in new_opts:
                    new_opts = re.sub(r"-vga\s+std", "-vga qxl", new_opts)
            if new_opts:
                toks_raw = shlex.split(new_opts) if hasattr(__import__("shlex"), "split") else new_opts.split()
                if not is_graphical:
                    filtered = []
                    ti = 0
                    while ti < len(toks_raw):
                        tl = toks_raw[ti].lower()
                        tn = toks_raw[ti + 1].lower() if ti + 1 < len(toks_raw) else ""
                        if tl == "-device" and (tn == "usb-tablet" or tn.startswith("usb-tablet,")):
                            ti += 2
                            continue
                        if tl == "-usbdevice" and tn in ("tablet", "usb-tablet"):
                            ti += 2
                            continue
                        if tl in ("-usb", "-device=usb-tablet", "-usbdevice=tablet", "-usbdevice=usb-tablet") or tl.startswith("-device=usb-tablet,"):
                            ti += 1
                            continue
                        filtered.append(toks_raw[ti])
                        ti += 1
                    new_opts = shlex.join(filtered)
                new_opts = re.sub(r"(?:^|\s)-no-hpet(?=\s|$)", " ", new_opts).strip()

            if not is_graphical and console in ("telnet", "serial"):
                if template == "bigip":
                    if "-vga none" in new_opts or "-vga cirrus" in new_opts:
                        new_opts = re.sub(r"-vga\s+(?:none|cirrus)", "-vga std", new_opts)
                    if new_opts and "-vga" not in new_opts:
                        new_opts += " -vga std"
                elif "-vga std" in new_opts or "-vga cirrus" in new_opts:
                    new_opts = re.sub(r"-vga\s+(std|cirrus)", "-vga none", new_opts)
                if new_opts:
                    if "-nographic" not in new_opts:
                        new_opts += " -nographic"
                    if "-vga" not in new_opts:
                        new_opts += " -vga none"
            if template == "cpsg" and new_opts:
                if re.search(r"-rtc\s+base=utc\b", new_opts, re.IGNORECASE):
                    new_opts = re.sub(r"-rtc\s+base=utc\b", "-rtc base=2022-12-31", new_opts, flags=re.IGNORECASE)
                elif "-rtc" not in new_opts:
                    new_opts += " -rtc base=2022-12-31"

            if new_opts:
                # Deduplicate repeated -cpu flags (e.g. upstream vtmgmt/vtsmart/vtbond/vtedge/catvedge `-cpu host ... -cpu host`)
                toks = new_opts.split()
                deduped = []
                seen_cpu_flag = False
                ti = 0
                while ti < len(toks):
                    tl = toks[ti].lower()
                    if tl == "-cpu" and ti + 1 < len(toks):
                        if not seen_cpu_flag:
                            deduped.extend([toks[ti], toks[ti + 1]])
                            seen_cpu_flag = True
                        ti += 2
                        continue
                    if tl.startswith("-cpu="):
                        if not seen_cpu_flag:
                            deduped.append(toks[ti])
                            seen_cpu_flag = True
                        ti += 1
                        continue
                    deduped.append(toks[ti])
                    ti += 1
                new_opts = " ".join(deduped)
                if template in WLC_WIFI_CPU_TEMPLATES and not seen_cpu_flag:
                    new_opts = (new_opts + " -cpu host,+invtsc,migratable=no").strip()

            new_opts = re.sub(r"\s+", " ", new_opts).strip()
            if new_opts != opts:
                node.set("qemu_options", new_opts)
                modified = True
                changes_in_file += 1

        lab_dir = os.path.dirname(unl_path)
        cfg_dir = os.path.join(lab_dir, "configs")
        if os.path.isdir(cfg_dir):
            cfgs = [c for c in os.listdir(cfg_dir) if c.endswith(".cfg") and os.path.isfile(os.path.join(cfg_dir, c))]
            if cfgs:
                cfg_files_map = {}
                for c in cfgs:
                    c_path = os.path.join(cfg_dir, c)
                    c_base = os.path.splitext(c)[0]
                    clean_c = re.sub(r"(_startup|_initial|_config|-startup|-initial)$", "", c_base, flags=re.I)
                    cfg_files_map[normalize_name(c_base)] = c_path
                    cfg_files_map[normalize_name(clean_c)] = c_path
                    m = re.match(r"^(\d+)[_-](.*)$", c_base)
                    if m:
                        cfg_files_map[f"id_{m.group(1)}"] = c_path
                        cfg_files_map[f"id_{m.group(1)}_{normalize_name(m.group(2))}"] = c_path

                configs_elem = root.find("configs")
                if configs_elem is None:
                    configs_elem = root.find(".//configs")
                if configs_elem is None:
                    configs_elem = ET.SubElement(root, "configs")

                existing_cfgs = {}
                for c in configs_elem.findall("config"):
                    cid = c.get("id")
                    if cid:
                        existing_cfgs[cid] = c

                for node in nodes:
                    nid = (node.get("id") or "").strip()
                    if not nid:
                        continue
                    nname = node.get("name", "")
                    target_cfg_file = match_node_to_cfg(nid, nname, cfg_files_map)
                    if target_cfg_file and os.path.isfile(target_cfg_file):
                        try:
                            with open(target_cfg_file, "rb") as fp:
                                cfg_bytes = fp.read()
                            if cfg_bytes.strip():
                                b64_content = base64.b64encode(cfg_bytes).decode("ascii")
                                if nid in existing_cfgs:
                                    if existing_cfgs[nid].text != b64_content:
                                        existing_cfgs[nid].text = b64_content
                                        modified = True
                                        changes_in_file += 1
                                else:
                                    cfg_node = ET.SubElement(configs_elem, "config", {"id": nid})
                                    cfg_node.text = b64_content
                                    existing_cfgs[nid] = cfg_node
                                    modified = True
                                    changes_in_file += 1

                                if node.get("config") != "1":
                                    node.set("config", "1")
                                    modified = True
                                    changes_in_file += 1
                        except Exception:
                            pass

        if vios_node_ids or iol_nodes_meta:
            for cfg_node in root.findall(".//config"):
                cid = (cfg_node.get("id") or "").strip()
                if cid in vios_node_ids and cfg_node.text:
                    new_b64, cfg_changed = _normalize_b64_vios_config(cfg_node.text)
                    if cfg_changed:
                        cfg_node.text = new_b64
                        modified = True
                        changes_in_file += 1
                elif cid in iol_nodes_meta and cfg_node.text:
                    iol_img, iol_tpl = iol_nodes_meta[cid]
                    new_b64, cfg_changed = _normalize_b64_iol_l2_config(
                        cfg_node.text, image_name=iol_img, template_name=iol_tpl
                    )
                    if cfg_changed:
                        cfg_node.text = new_b64
                        modified = True
                        changes_in_file += 1

        if modified:
            lab_flock = _acquire_lab_flock(unl_path)
            st_check = os.stat(unl_path)
            if (st_check.st_mtime_ns, st_check.st_size) != (orig_st.st_mtime_ns, orig_st.st_size):
                raise _LabBusyError(f"{unl_path} modified concurrently; deferring rewrite")
            _backup_unl_file(unl_path, backup_root=backup_root)
            tmp_path = f"{unl_path}.tmp.{os.getpid()}"
            tree.write(tmp_path, encoding="utf-8", xml_declaration=True)
            if os.name == "posix":
                try:
                    import grp, pwd
                    uid = pwd.getpwnam("www-data").pw_uid
                    gid = grp.getgrnam("www-data").gr_gid
                    os.chown(tmp_path, uid, gid)
                except Exception:
                    pass
            os.chmod(tmp_path, 0o644)
            os.replace(tmp_path, unl_path)
            tmp_path = None
            print(f"[+] Sanitized & configured {unl_path} ({changes_in_file} changes)")
            return True

    except _LabBusyError:
        raise
    except Exception as e:
        print(f"[!] Warning on {unl_path}: {e}")
    finally:
        if tmp_path and os.path.exists(tmp_path):
            try:
                os.remove(tmp_path)
            except Exception:
                pass
        if lab_flock is not None:
            try:
                fcntl.flock(lab_flock.fileno(), fcntl.LOCK_UN)
                lab_flock.close()
            except Exception:
                pass
    return False


def _run_target(target, upgrade_nic, cache_file=None, backup_root=BACKUP_ROOT):
    if os.path.isfile(target) and target.endswith(".unl"):
        try:
            sanitized = sanitize_unl_file(target, upgrade_nic=upgrade_nic, backup_root=backup_root)
        except _LabBusyError as e:
            print(f"[*] Deferred busy lab {target}: {e}")
            return 0
        try:
            cache = load_cache(cache_file)
            st = os.stat(target)
            cache[os.path.abspath(target)] = {
                "mtime": st.st_mtime,
                "size": st.st_size,
                "cfg_sig": _config_state_sig(target),
                "v": SANITIZER_VERSION,
            }
            save_cache(cache, cache_file)
        except Exception:
            pass
        print(f"Done. Result: {'Updated' if sanitized else 'No changes needed'}")
        return 0

    if not os.path.isdir(target):
        print(f"Error: Target {target} is neither a .unl file nor a directory.")
        return 1

    print(f"[*] Scanning labs in {target}...")
    cache = load_cache(cache_file)
    count = 0
    total = 0
    skipped = 0
    dirty_since_save = 0

    for root_dir, _, files in os.walk(target):
        for fname in files:
            if fname.endswith(".unl"):
                total += 1
                full_p = os.path.join(root_dir, fname)
                abs_p = os.path.abspath(full_p)
                try:
                    st = os.stat(full_p)
                    cfg_sig = _config_state_sig(full_p)
                    c_entry = cache.get(abs_p)
                    if (
                        c_entry
                        and c_entry.get("v") == SANITIZER_VERSION
                        and c_entry.get("mtime_ns", c_entry.get("mtime")) == st.st_mtime_ns
                        and c_entry.get("size") == st.st_size
                        and c_entry.get("cfg_sig", "") == cfg_sig
                    ):
                        skipped += 1
                        continue
                except OSError:
                    continue

                try:
                    san_res = sanitize_unl_file(full_p, upgrade_nic=upgrade_nic, backup_root=backup_root)
                    if san_res is True:
                        count += 1
                    elif san_res is None:
                        continue
                except _LabBusyError:
                    continue

                try:
                    new_st = os.stat(full_p)
                    cache[abs_p] = {
                        "mtime_ns": new_st.st_mtime_ns,
                        "mtime": new_st.st_mtime,
                        "size": new_st.st_size,
                        "cfg_sig": _config_state_sig(full_p),
                        "v": SANITIZER_VERSION,
                    }
                    dirty_since_save += 1
                    if dirty_since_save >= 50:
                        save_cache(cache, cache_file)
                        dirty_since_save = 0
                except OSError:
                    pass

    if dirty_since_save > 0:
        save_cache(cache, cache_file)

    locks_cleaned = _cleanup_stale_lab_locks(target)
    if locks_cleaned:
        print(f"[+] Cleaned {locks_cleaned} stale .lock.flock files in {target}.")
    tmp_cleaned = _cleanup_stale_master_placement_dirs()
    if tmp_cleaned:
        print(f"[+] Removed {tmp_cleaned} stale Master workspace dir(s) for Satellite-placed nodes (Bug 15).")
    print(f"[SUCCESS] Scanned {total} labs. Skipped (unchanged): {skipped}. Processed: {total - skipped}. Sanitized: {count} labs.")
    return 0


def main():
    parser = argparse.ArgumentParser(description="PNET-GO Lab Sanitizer & Config Auto-Embedder")
    parser.add_argument("target", nargs="?", default="/opt/unetlab/labs", help="Target .unl file or directory")
    parser.add_argument("--keep-e1000", action="store_true", help="Do not upgrade e1000 NICs to virtio-net-pci")
    parser.add_argument("--no-backup", action="store_true", help="Do not write .orig backups (used in temporary tests)")
    parser.add_argument("--cache-file", default=None, help="Custom cache JSON file path")
    args = parser.parse_args()

    upgrade_nic = not args.keep_e1000
    backup_root = None if args.no_backup else BACKUP_ROOT

    lock_fp = None
    if fcntl is not None and os.name == "posix":
        os.makedirs(os.path.dirname(LOCK_FILE), exist_ok=True)
        try:
            lock_fp = open(LOCK_FILE, "w")
            fcntl.flock(lock_fp.fileno(), fcntl.LOCK_EX)
        except OSError as e:
            print(f"[!] Could not acquire sanitizer lock {LOCK_FILE}: {e}", file=sys.stderr)
            return 1

    try:
        return _run_target(args.target, upgrade_nic, cache_file=args.cache_file, backup_root=backup_root)
    finally:
        if lock_fp is not None:
            try:
                fcntl.flock(lock_fp.fileno(), fcntl.LOCK_UN)
                lock_fp.close()
            except Exception:
                pass


if __name__ == "__main__":
    sys.exit(main())
