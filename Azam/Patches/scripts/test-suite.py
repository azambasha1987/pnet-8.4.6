#!/usr/bin/env python3
"""
PNETLab 8.4.6 Automated Optimization & Platform Hardening Test Suite (36-Point Verification)
Validates hypervisor, kernel, network, database, boot hygiene, IOSv config preservation, cluster health, and self-healing layers.
Author: Azam Basha (AzamLabs)
"""

import base64
import glob
import importlib.util
import os
try:
    import pwd
except ImportError:
    pwd = None
import re
import shutil
import subprocess
import sys
import tempfile
import time


def run_cmd(cmd, timeout=15):
    try:
        res = subprocess.run(cmd, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, check=True, timeout=timeout)
        return True, res.stdout.strip()
    except subprocess.CalledProcessError as e:
        return False, e.stderr.strip() or e.stdout.strip()
    except (FileNotFoundError, subprocess.TimeoutExpired) as e:
        return False, str(e)


def test_opt1_qemu_wrapper_transformation():
    """Test 1: Verify QEMU wrapper and dpkg-divert interceptions."""
    wrapper = "/usr/local/bin/pnet-qemu-wrapper"
    if not os.path.isfile(wrapper) or not os.access(wrapper, os.X_OK):
        return False, "pnet-qemu-wrapper not found or not executable"

    with open(wrapper, "r", encoding="utf-8", errors="ignore") as f:
        src = f.read()
    required = ["aio=io_uring", "discard=unmap", "detect-zeroes=unmap", "+invtsc", "-vga", "_PNET_QEMU_WRAPPED", "*/vios*", "PIPEWIRE_DEBUG", "pnet_snd0"]
    missing = [r for r in required if r not in src]
    if missing:
        return False, f"Wrapper missing optimizations: {missing}"

    for qbin in ("/usr/bin/qemu-system-x86_64", "/usr/bin/qemu-system-i386"):
        if os.path.isfile(qbin):
            ok_d, out_d = run_cmd(["dpkg-divert", "--list", qbin])
            if not ok_d or f"{os.path.basename(qbin)}.real" not in out_d:
                return False, f"{qbin} is not diverted to .real"
            with open(qbin, "r", encoding="utf-8", errors="ignore") as f2:
                if f2.read() != src:
                    return False, f"{qbin} is out of sync with /usr/local/bin/pnet-qemu-wrapper"

    # Runtime safeguard behavioral test (isolated dummy .real binary in tmpdir)
    with tempfile.TemporaryDirectory() as tmpdir:
        wcopy = os.path.join(tmpdir, "qemu-system-x86_64")
        rcopy = os.path.join(tmpdir, "qemu-system-x86_64.real")
        shutil.copy2(wrapper, wcopy)
        os.chmod(wcopy, 0o755)
        with open(rcopy, "w", encoding="utf-8") as rf:
            rf.write("#!/bin/sh\nif [ \"$1\" = \"--version\" ]; then echo 'QEMU emulator version 10.2.1'; exit 0; fi\nprintf '%s\\n' \"$@\"\n")
        os.chmod(rcopy, 0o755)

        vios_dir = os.path.join(tmpdir, "vios_node")
        os.makedirs(vios_dir, exist_ok=True)
        with open(os.path.join(vios_dir, "viosl2-2020.yaml"), "w", encoding="utf-8") as yf:
            yf.write("id: iosvl2\n")
        res_vios = subprocess.run(
            [wcopy, "-nographic", "-hda", "virtioa.qcow2",
             "-m", "512",
             "-device", "virtio-net-pci,netdev=net0,mac=50:00:00:01:00:00",
             "-netdev", "tap,id=net0,ifname=vunl1_0,script=no,vhost=on",
             "-device=driver=virtio-net-pci,netdev=net1",
             "-device", "e1000,netdev=net2", "-device", "e1000,netdev=net3",
             "-device", "e1000,netdev=net4", "-device", "e1000,netdev=net5",
             "-device", "e1000,netdev=net6", "-device", "e1000,netdev=net7",
             "-device", "e1000,netdev=net8"],
            cwd=vios_dir, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, check=True, timeout=15
        )
        vios_args = res_vios.stdout.splitlines()
        if "e1000,netdev=net0,mac=50:00:00:01:00:00" not in vios_args or "-device=driver=e1000,netdev=net1" not in vios_args:
            return False, f"Wrapper did not force virtio-net-pci -> e1000 for viosl2: {vios_args}"
        if any("vhost=" in a for a in vios_args):
            return False, f"Wrapper left vhost=on attached to non-virtio e1000 TAP: {vios_args}"
        if any("virtio-balloon" in a for a in vios_args):
            return False, f"Wrapper injected virtio-balloon-pci onto viosl2: {vios_args}"
        if "-m" not in vios_args or vios_args[vios_args.index("-m") + 1] != "768":
            return False, f"Wrapper did not enforce 768 MB RAM floor on >=9 NIC viosl2: {vios_args}"

        # Also test YAML-less vios image detected via qcow2 backing-file header (e.g. vios-15.9.3-M12)
        vios_noyaml_dir = os.path.join(tmpdir, "vios_noyaml")
        os.makedirs(vios_noyaml_dir, exist_ok=True)
        with open(os.path.join(vios_noyaml_dir, "virtioa.qcow2"), "wb") as qf:
            qf.write(b"QFI\xfb\x00\x00\x00\x03" + b"/opt/unetlab/addons/qemu/vios-15.9.3-M12/virtioa.qcow2".ljust(256, b"\x00"))
        res_noyaml = subprocess.run(
            [wcopy, "-nographic", "-drive", "file=virtioa.qcow2,if=virtio,cache=writeback",
             "-device", "e1000,netdev=net0", "-device", "virtio-net-pci,netdev=net1"],
            cwd=vios_noyaml_dir, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, check=True, timeout=15
        )
        ny_args = res_noyaml.stdout.splitlines()
        if "e1000,netdev=net0" not in ny_args or "e1000,netdev=net1" not in ny_args:
            return False, f"Wrapper failed qcow2-header vios detection (no-YAML image): {ny_args}"
        if not any("file=virtioa.qcow2" in a and "cache=writethrough" in a and "cache=writeback" not in a for a in ny_args):
            return False, f"Wrapper did not enforce cache=writethrough on vios qcow2 drive: {ny_args}"

        # Verify opt-in upgrade for csr1000v (with vhost=on on virtio-net-pci), ASAv virtio preservation, and Windows relative qcow2 protection
        csr_dir = os.path.join(tmpdir, "csr_node")
        os.makedirs(csr_dir, exist_ok=True)
        res_csr = subprocess.run(
            [wcopy, "-nographic", "-hda", "/opt/unetlab/addons/qemu/csr1000v-17/virtioa.qcow2",
             "-netdev", "tap,id=net0,ifname=vunl2_0,script=no",
             "-device", "e1000,netdev=net0"],
            cwd=csr_dir, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, check=True, timeout=15
        )
        csr_args = res_csr.stdout.splitlines()
        if "virtio-net-pci,netdev=net0,csum=off,gso=off" not in csr_args:
            return False, f"Wrapper failed to upgrade csr1000v e1000 -> virtio-net-pci,csum=off,gso=off: {csr_args}"
        if os.path.exists("/dev/vhost-net") and not any("vhost=on" in a for a in csr_args):
            return False, f"Wrapper missed vhost=on on virtio-net-pci csr1000v TAP: {csr_args}"

        asav_dir = os.path.join(tmpdir, "asav_node")
        os.makedirs(asav_dir, exist_ok=True)
        res_asav = subprocess.run(
            [wcopy, "-nographic", "-hda", "/opt/unetlab/addons/qemu/asav-9.24.1/virtioa.qcow2",
             "-device", "virtio-net-pci,netdev=net0"],
            cwd=asav_dir, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, check=True, timeout=15
        )
        if "virtio-net-pci,netdev=net0,csum=off,gso=off" not in res_asav.stdout.splitlines():
            return False, f"Wrapper failed ASAv virtio-net-pci csum=off guard: {res_asav.stdout.splitlines()}"

        win_dir = os.path.join(tmpdir, "win_node")
        os.makedirs(win_dir, exist_ok=True)
        with open(os.path.join(win_dir, "virtioa.qcow2"), "wb") as qf:
            qf.write(b"QFI\xfb\x00\x00\x00\x03" + b"/opt/unetlab/addons/qemu/win-10-x64-21H1v1/virtioa.qcow2".ljust(256, b"\x00"))
        res_win = subprocess.run(
            [wcopy, "-nographic", "-drive", "file=virtioa.qcow2,if=virtio", "-device", "e1000,netdev=net0"],
            cwd=win_dir, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, check=True, timeout=15
        )
        if "e1000,netdev=net0" not in res_win.stdout.splitlines():
            return False, f"Wrapper rewrote relative Windows qcow2 e1000 -> virtio-net-pci: {res_win.stdout.splitlines()}"

        # Regression test: Nexus 9000v (two-token -device virtio-balloon-pci + SATA AHCI drive)
        nxos_dir = os.path.join(tmpdir, "nxos_node")
        os.makedirs(nxos_dir, exist_ok=True)
        with open(os.path.join(nxos_dir, "nxosv9k-10.6.2.F.yaml"), "w", encoding="utf-8") as yf:
            yf.write("id: nxosv9k\n")
        res_nxos = subprocess.run(
            [wcopy, "-nographic", "-m", "8192",
             "-drive", "file=sataa.qcow2,if=none,id=drive-sata-disk0,format=qcow2",
             "-device", "e1000,netdev=net0",
             "-device", "virtio-balloon-pci"],
            cwd=nxos_dir, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, check=True, timeout=15
        )
        nxos_args = res_nxos.stdout.splitlines()
        balloon_hits = [a for a in nxos_args if "virtio-balloon" in a]
        if len(balloon_hits) != 0:
            return False, f"Wrapper injected unneeded virtio-balloon on nxosv9k: {balloon_hits}"
        if any("file=sataa.qcow2" in a and "aio=io_uring" in a for a in nxos_args):
            return False, f"Wrapper injected aio=io_uring onto AHCI/SATA disk: {nxos_args}"
        if "-m" not in nxos_args or nxos_args[nxos_args.index("-m") + 1] != "6144":
            return False, f"Wrapper did not tune default nxosv9k 8192->6144 MB: {nxos_args}"
        # Verify cache=none (O_DIRECT) is injected on disk-backed filesystems (e.g. /var/tmp on ext4)
        var_nxos = tempfile.mkdtemp(dir="/var/tmp") if os.path.isdir("/var/tmp") else nxos_dir
        try:
            with open(os.path.join(var_nxos, "nxosv9k-10.6.2.F.yaml"), "w", encoding="utf-8") as yf:
                yf.write("id: nxosv9k\n")
            res_var_nxos = subprocess.run(
                [wcopy, "-nographic", "-m", "6144",
                 "-drive", "file=sataa.qcow2,if=none,id=drive-sata-disk0,format=qcow2",
                 "-device", "e1000,netdev=net0"],
                cwd=var_nxos, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, check=True, timeout=15
            )
            fs_check = subprocess.run(["stat", "-f", "-c", "%T", var_nxos], stdout=subprocess.PIPE, text=True, check=False).stdout.strip()
            if fs_check in ("ext2/ext3", "xfs", "btrfs", "f2fs", "zfs"):
                if not any("file=sataa.qcow2" in a and "cache=none" in a for a in res_var_nxos.stdout.splitlines()):
                    return False, f"Wrapper did not inject cache=none on {fs_check} nxosv9k drive: {res_var_nxos.stdout.splitlines()}"
                # Also verify pnetlab-execd's explicit cache=writeback on if=virtio (ISE/Cat9kv/C8000v/Win) is rewritten -> cache=none
                res_var_virtio = subprocess.run(
                    [wcopy, "-nographic", "-m", "8192",
                     "-drive", "file=/opt/unetlab/addons/qemu/ise-3.5.0/virtioa.qcow2,if=virtio,bus=1,unit=0,cache=writeback,aio=threads",
                     "-device", "e1000,netdev=net0"],
                    cwd=var_nxos, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, check=True, timeout=15
                )
                v_args = res_var_virtio.stdout.splitlines()
                if not any("virtioa.qcow2" in a and "cache=none" in a and "cache=writeback" not in a for a in v_args):
                    return False, f"Wrapper did not override cache=writeback -> cache=none on virtio drive: {v_args}"
        finally:
            if var_nxos != nxos_dir:
                shutil.rmtree(var_nxos, ignore_errors=True)

        # Regression test: ISE 3.x virtio-net-pci opt-in + runtime -cpu host,+invtsc,migratable=no injection
        ise_dir = os.path.join(tmpdir, "ise_node")
        os.makedirs(ise_dir, exist_ok=True)
        res_ise = subprocess.run(
            [wcopy, "-nographic", "-hda", "/opt/unetlab/addons/qemu/ise-3.5.0/virtioa.qcow2",
             "-device", "e1000,netdev=net0", "-netdev", "tap,id=net0,ifname=vunl3_0,script=no"],
            cwd=ise_dir, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, check=True, timeout=15
        )
        ise_args = res_ise.stdout.splitlines()
        if "virtio-net-pci,netdev=net0,csum=off,gso=off" not in ise_args:
            return False, f"Wrapper failed to upgrade ISE e1000 -> virtio-net-pci,csum=off,gso=off: {ise_args}"
        if os.path.exists("/dev/kvm") and "host,+invtsc,migratable=no" not in ise_args:
            return False, f"Wrapper failed to inject -cpu host,+invtsc,migratable=no on ISE without -cpu: {ise_args}"
        if not any("virtio-balloon-pci" in a and "free-page-reporting=on" in a for a in ise_args):
            return False, f"Wrapper failed to enable free-page-reporting=on on ISE balloon: {ise_args}"

        # Regression test: FTDv/FMCv free-page-reporting=on balloon optimization
        ftd_dir = os.path.join(tmpdir, "ftd_node")
        os.makedirs(ftd_dir, exist_ok=True)
        res_ftd = subprocess.run(
            [wcopy, "-vnc", ":10", "-hda", "/opt/unetlab/addons/qemu/ftd7-10.0.0/virtioa.qcow2",
             "-device", "virtio-net-pci,netdev=net0", "-netdev", "tap,id=net0,ifname=vunl4_0,script=no"],
            cwd=ftd_dir, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, check=True, timeout=15
        )
        ftd_args = res_ftd.stdout.splitlines()
        if not any("virtio-balloon-pci" in a and "free-page-reporting=on" in a for a in ftd_args):
            return False, f"Wrapper failed to enable free-page-reporting=on on FTD balloon: {ftd_args}"

        # Regression test: XRv9k / XRv (-realtime removed in QEMU 10.x) & vJunosEvo (invalid machine svm=on) & vSRX3 (-nodefconfig)
        # XRv9k 26.1.1 verified live on Satellite 1: FPR reclaims 10.4 GB (13.97 -> 3.55 GB RSS), needs 20480 MB + host,+invtsc + OVMF
        xrv9k_dir = os.path.join(tmpdir, "xrv9k_node")
        os.makedirs(xrv9k_dir, exist_ok=True)
        res_xrv = subprocess.run(
            [wcopy, "-nographic", "-m", "16384", "-cpu", "qemu64,+ssse3,+sse4.1,+sse4.2",
             "-hda", "/opt/unetlab/addons/qemu/xrv9k-26.1.1/virtioa.qcow2",
             "-machine", "type=pc,svm=on,accel=kvm", "-realtime", "mlock=off", "-nodefconfig",
             "-device", "e1000,netdev=net0", "-device", "virtio-balloon-pci"],
            cwd=xrv9k_dir, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, check=True, timeout=15
        )
        xrv_args = res_xrv.stdout.splitlines()
        if any(a == "-realtime" or a.startswith("-realtime=") for a in xrv_args):
            return False, f"Wrapper left removed -realtime option for QEMU 10.2: {xrv_args}"
        if any("svm=" in a for a in xrv_args):
            return False, f"Wrapper left invalid machine svm= property: {xrv_args}"
        if "-nodefconfig" in xrv_args or "-no-user-config" not in xrv_args:
            return False, f"Wrapper failed to translate -nodefconfig -> -no-user-config: {xrv_args}"
        if len([a for a in xrv_args if "virtio-balloon" in a]) != 1:
            return False, f"Wrapper duplicated virtio-balloon on xrv9k: {xrv_args}"
        if not any("free-page-reporting=on" in a for a in xrv_args):
            return False, f"Wrapper missed free-page-reporting=on on xrv9k: {xrv_args}"
        if xrv_args[xrv_args.index("-m") + 1] != "20480":
            return False, f"Wrapper did not bump xrv9k-26.1.1 16384->20480 MB: {xrv_args}"
        if os.path.exists("/dev/kvm") and "host,+invtsc,migratable=no" not in xrv_args:
            return False, f"Wrapper did not upgrade xrv9k qemu64 -> host,+invtsc,migratable=no: {xrv_args}"
        if os.path.isfile("/opt/qemu/share/qemu/OVMF.fd") and "/opt/qemu/share/qemu/OVMF.fd" not in xrv_args:
            return False, f"Wrapper did not inject OVMF.fd for xrv9k-26.1.1 without pflash: {xrv_args}"
        if "e1000,netdev=net0" not in xrv_args:
            return False, f"Wrapper did not preserve e1000 NIC on xrv9k: {xrv_args}"

        # Satellite 1 regression tests: FortiGate vs FortiAnalyzer, Palo Alto 11.2.5, catvalid/catcontrol 1024/1
        fgt_dir = os.path.join(tmpdir, "fgt_node")
        os.makedirs(fgt_dir, exist_ok=True)
        r_fgt = subprocess.run(
            [wcopy, "-nographic", "-m", "1024", "-smp", "1",
             "-hda", "/opt/unetlab/addons/qemu/fortinet-FGT-v7.6.2.F-build3462/virtioa.qcow2",
             "-device", "e1000,netdev=net0", "-netdev", "tap,id=net0,ifname=vunl12_0,script=no"],
            cwd=fgt_dir, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, check=True, timeout=15,
        )
        fa = r_fgt.stdout.splitlines()
        if fa[fa.index("-m") + 1] != "1024" or not any("free-page-reporting=on" in a for a in fa):
            return False, f"Wrapper failed FortiGate 1024/FPR rule: {fa}"
        if os.path.exists("/dev/kvm") and "host,+invtsc,migratable=no" not in fa:
            return False, f"Wrapper missed host,+invtsc on FortiGate: {fa}"

        faz_dir = os.path.join(tmpdir, "faz_node")
        os.makedirs(faz_dir, exist_ok=True)
        r_faz = subprocess.run(
            [wcopy, "-name", "fortinet", "-nographic", "-m", "1024", "-smp", "1",
             "-hda", "/opt/unetlab/addons/qemu/fortinet-faz-7.6.2-lab/virtioa.qcow2",
             "-device", "e1000,netdev=net0", "-netdev", "tap,id=net0,ifname=vunl13_0,script=no"],
            cwd=faz_dir, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, check=True, timeout=15,
        )
        fza = r_faz.stdout.splitlines()
        if fza[fza.index("-m") + 1] != "4096" or "cpus=2,sockets=1,cores=2,threads=1" not in fza:
            return False, f"Wrapper failed FortiAnalyzer 4096/2 floor rule (with -name fortinet): {fza}"

        # Relative qcow2 backing-file FAZ detection when execd passes -name fortinet
        faz_rel_dir = os.path.join(tmpdir, "faz_rel_node")
        os.makedirs(faz_rel_dir, exist_ok=True)
        with open(os.path.join(faz_rel_dir, "virtioa.qcow2"), "wb") as qf:
            qf.write(b"QFI\xfb\x00\x00\x00\x03" + b"/opt/unetlab/addons/qemu/fortinet-FAZ-v7.6.2.F-build3415/virtioa.qcow2".ljust(256, b"\x00"))
        r_faz_rel = subprocess.run(
            [wcopy, "-name", "fortinet", "-nographic", "-m", "2048", "-smp", "2",
             "-drive", "file=virtioa.qcow2,if=virtio"],
            cwd=faz_rel_dir, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, check=True, timeout=15,
        )
        fzra = r_faz_rel.stdout.splitlines()
        if fzra[fzra.index("-m") + 1] != "4096" or "cpus=2,sockets=1,cores=2,threads=1" not in fzra:
            return False, f"Wrapper failed relative qcow2 FortiAnalyzer 4096/2 floor rule: {fzra}"

        pa_dir = os.path.join(tmpdir, "pa_node")
        os.makedirs(pa_dir, exist_ok=True)
        r_pa = subprocess.run(
            [wcopy, "-nographic", "-m", "8192", "-smp", "4",
             "-hda", "/opt/unetlab/addons/qemu/paloalto-11.2.5/virtioa.qcow2",
             "-device", "e1000,netdev=net0", "-netdev", "tap,id=net0,ifname=vunl14_0,script=no"],
            cwd=pa_dir, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, check=True, timeout=15,
        )
        paa = r_pa.stdout.splitlines()
        if paa[paa.index("-m") + 1] != "6144" or "cpus=2,sockets=1,cores=2,threads=1" not in paa:
            return False, f"Wrapper failed Palo Alto 8192/4 -> 6144/2 tuning: {paa}"
        if "virtio-net-pci,netdev=net0,csum=off,gso=off" not in paa or not any("free-page-reporting=on" in a for a in paa):
            return False, f"Wrapper failed Palo Alto virtio/FPR optimization: {paa}"

        cv_dir = os.path.join(tmpdir, "cv_node")
        os.makedirs(cv_dir, exist_ok=True)
        r_cv = subprocess.run(
            [wcopy, "-nographic", "-m", "2048", "-smp", "2",
             "-hda", "/opt/unetlab/addons/qemu/catvalid-20.18.2.1-interview/virtioa.qcow2"],
            cwd=cv_dir, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, check=True, timeout=15,
        )
        cva = r_cv.stdout.splitlines()
        if cva[cva.index("-m") + 1] != "1024" or "cpus=1,sockets=1,cores=1,threads=1" not in cva:
            return False, f"Wrapper failed catvalid 2048/2 -> 1024/1 tuning: {cva}"

        # Regression test: single-token -device=virtio-balloon-pci (must not inject duplicate balloon0)
        # + c9800cl virtio-net-pci opt-in + vmxnet3 non-vMX non-upgrade guard
        bal_eq_dir = os.path.join(tmpdir, "bal_eq_node")
        os.makedirs(bal_eq_dir, exist_ok=True)
        res_bal_eq = subprocess.run(
            [wcopy, "-nographic", "-hda", "/opt/unetlab/addons/qemu/c9800cl-17.12/virtioa.qcow2",
             "-device=virtio-balloon-pci", "-device", "e1000,netdev=net0"],
            cwd=bal_eq_dir, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, check=True, timeout=15
        )
        bal_eq_args = res_bal_eq.stdout.splitlines()
        if len([a for a in bal_eq_args if "virtio-balloon" in a]) != 1:
            return False, f"Wrapper duplicated -device=virtio-balloon-pci: {bal_eq_args}"
        if "virtio-net-pci,netdev=net0,csum=off,gso=off" not in bal_eq_args:
            return False, f"Wrapper failed c9800cl VIRTIO_NET_OPTIN upgrade: {bal_eq_args}"

        # Regression test: Winserver ADCS virtio-net-pci must force-downgrade to e1000 (no NetKVM driver)
        wsrv_dir = os.path.join(tmpdir, "wsrv_node")
        os.makedirs(wsrv_dir, exist_ok=True)
        res_wsrv = subprocess.run(
            [wcopy, "-vnc", ":10", "-hda", "/opt/unetlab/addons/qemu/winserver-S2012-R2-x64-adcs/virtioa.qcow2",
             "-device", "virtio-net-pci,netdev=net0", "-netdev", "tap,id=net0,ifname=vunl9_0,script=no,vhost=on"],
            cwd=wsrv_dir, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, check=True, timeout=15
        )
        wsrv_args = res_wsrv.stdout.splitlines()
        if "e1000,netdev=net0" not in wsrv_args or any("vhost=" in a for a in wsrv_args):
            return False, f"Wrapper did not force winserver virtio-net-pci -> e1000 cleanly: {wsrv_args}"

        vmxnet_dir = os.path.join(tmpdir, "generic_node")
        os.makedirs(vmxnet_dir, exist_ok=True)
        res_vmxnet = subprocess.run(
            [wcopy, "-nographic", "-hda", "/opt/unetlab/addons/qemu/custom-appliance/virtioa.qcow2",
             "-device", "vmxnet3,netdev=net0", "-device", "e1000,netdev=net1"],
            cwd=vmxnet_dir, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, check=True, timeout=15
        )
        if any("virtio-net-pci,netdev=net1" in ln for ln in res_vmxnet.stdout.splitlines()):
            return False, f"Wrapper matched vmxnet3 NIC as Juniper vMX opt-in: {res_vmxnet.stdout.splitlines()}"

        # Regression test: x86 abstract `-device virtio-balloon` (e.g. 8.4.6 xrdvr.yml) -> virtio-balloon-pci
        xrdvr_dir = os.path.join(tmpdir, "xrdvr_node")
        os.makedirs(xrdvr_dir, exist_ok=True)
        res_xrdvr = subprocess.run(
            [wcopy, "-machine", "type=q35,kernel-irqchip=split,accel=kvm", "-nographic", "-device", "virtio-balloon"],
            cwd=xrdvr_dir, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, check=True, timeout=15,
        )
        xrdvr_args = res_xrdvr.stdout.splitlines()
        if "virtio-balloon-pci" not in xrdvr_args or "virtio-balloon" in xrdvr_args:
            return False, f"Wrapper did not normalize x86 abstract virtio-balloon -> virtio-balloon-pci: {xrdvr_args}"

        # Regression tests: R9-Master 40-image optimization audit rules
        bigip_dir = os.path.join(tmpdir, "bigip_node")
        os.makedirs(bigip_dir, exist_ok=True)
        r_bigip = subprocess.run(
            [wcopy, "-nographic", "-m", "4096", "-smp", "2",
             "-hda", "/opt/unetlab/addons/qemu/bigip-16.0.1-003-L1/virtioa.qcow2",
             "-vga", "none", "-device", "e1000,netdev=net0", "-netdev", "tap,id=net0,ifname=vunl10_0,script=no"],
            cwd=bigip_dir, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, check=True, timeout=15,
        )
        bip = r_bigip.stdout.splitlines()
        if "-vga" not in bip or bip[bip.index("-vga") + 1] != "std":
            return False, f"Wrapper failed to preserve -vga std for BIG-IP: {bip}"
        if bip[bip.index("-m") + 1] != "2048" or "cpus=1,sockets=1,cores=1,threads=1" not in bip:
            return False, f"Wrapper failed BIG-IP lean 4096/2 -> 2048/1 tuning: {bip}"
        if "virtio-net-pci,netdev=net0,csum=off,gso=off" not in bip or not any("free-page-reporting=on" in a for a in bip):
            return False, f"Wrapper failed BIG-IP virtio/FPR optimization: {bip}"

        # Base winserver-S2012-R2-x64 -> 2048 MB; role images (-adcs / -interview) stay 4096 MB
        r_ws_base = subprocess.run(
            [wcopy, "-vnc", ":23", "-m", "4096",
             "-hda", "/opt/unetlab/addons/qemu/winserver-S2012-R2-x64/virtioa.qcow2"],
            cwd=wsrv_dir, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, check=True, timeout=15,
        )
        if r_ws_base.stdout.splitlines()[r_ws_base.stdout.splitlines().index("-m") + 1] != "2048":
            return False, f"Wrapper did not lower base winserver 4096->2048 MB: {r_ws_base.stdout.splitlines()}"
        r_ws_adcs = subprocess.run(
            [wcopy, "-vnc", ":24", "-m", "4096",
             "-hda", "/opt/unetlab/addons/qemu/winserver-S2012-R2-x64-adcs/virtioa.qcow2"],
            cwd=wsrv_dir, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, check=True, timeout=15,
        )
        if r_ws_adcs.stdout.splitlines()[r_ws_adcs.stdout.splitlines().index("-m") + 1] != "4096":
            return False, f"Wrapper lowered ADCS winserver below 4096 MB: {r_ws_adcs.stdout.splitlines()}"
        # Truncated -name winserver-S2012-R2-x64-a with relative qcow2 backing -adcs must also stay 4096 MB
        ws_trunc_dir = os.path.join(tmpdir, "ws_adcs_trunc")
        os.makedirs(ws_trunc_dir, exist_ok=True)
        with open(os.path.join(ws_trunc_dir, "virtioa.qcow2"), "wb") as qf:
            qf.write(b"QFI\xfb\x00\x00\x00\x03" + b"/opt/unetlab/addons/qemu/winserver-S2012-R2-x64-adcs/virtioa.qcow2".ljust(256, b"\x00"))
        r_ws_trunc = subprocess.run(
            [wcopy, "-name", "winserver-S2012-R2-x64-a", "-vnc", ":25", "-m", "4096",
             "-drive", "file=virtioa.qcow2,if=virtio"],
            cwd=ws_trunc_dir, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, check=True, timeout=15,
        )
        if r_ws_trunc.stdout.splitlines()[r_ws_trunc.stdout.splitlines().index("-m") + 1] != "4096":
            return False, f"Wrapper lowered truncated-name ADCS winserver below 4096 MB: {r_ws_trunc.stdout.splitlines()}"
        ws_base_dir = os.path.join(tmpdir, "ws_base_rel")
        os.makedirs(ws_base_dir, exist_ok=True)
        with open(os.path.join(ws_base_dir, "virtioa.qcow2"), "wb") as qf:
            qf.write(b"QFI\xfb\x00\x00\x00\x03" + b"/opt/unetlab/addons/qemu/winserver-S2012-R2-x64/virtioa.qcow2".ljust(256, b"\x00"))
        r_ws_brel = subprocess.run(
            [wcopy, "-name", "SRV1", "-vnc", ":26", "-m", "4096",
             "-drive", "file=virtioa.qcow2,if=virtio"],
            cwd=ws_base_dir, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, check=True, timeout=15,
        )
        if r_ws_brel.stdout.splitlines()[r_ws_brel.stdout.splitlines().index("-m") + 1] != "2048":
            return False, f"Wrapper failed relative base winserver 4096->2048 MB: {r_ws_brel.stdout.splitlines()}"

        cpsg_dir = os.path.join(tmpdir, "cpsg_node")
        os.makedirs(cpsg_dir, exist_ok=True)
        r_cpsg = subprocess.run(
            [wcopy, "-nographic", "-m", "6144", "-rtc", "base=utc",
             "-hda", "/opt/unetlab/addons/qemu/cpsg-R81.20-Licensed/hda.qcow2",
             "-device", "e1000,netdev=net0", "-netdev", "tap,id=net0,ifname=vunl11_0,script=no"],
            cwd=cpsg_dir, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, check=True, timeout=15,
        )
        cpa = r_cpsg.stdout.splitlines()
        if "-rtc" not in cpa or cpa[cpa.index("-rtc") + 1] != "base=2022-12-31":
            return False, f"Wrapper failed CPSG -rtc base=2022-12-31 preservation: {cpa}"
        if "-m" not in cpa or cpa[cpa.index("-m") + 1] != "4096":
            return False, f"Wrapper failed CPSG 6144->4096 tuning: {cpa}"
        if "virtio-net-pci,netdev=net0,csum=off,gso=off" not in cpa or not any("free-page-reporting=on" in a for a in cpa):
            return False, f"Wrapper failed CPSG virtio/FPR optimization: {cpa}"

        meraki_dir = os.path.join(tmpdir, "meraki_node")
        os.makedirs(meraki_dir, exist_ok=True)
        r_mer = subprocess.run(
            [wcopy, "-vnc", ":20", "-usbdevice", "tablet", "-m", "2048",
             "-drive", "file=/opt/unetlab/addons/qemu/linux-meraki-vmx-18.211.6/virtioa.qcow2,if=virtio,cache=writeback",
             "-device", "e1000,netdev=net0"],
            cwd=meraki_dir, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, check=True, timeout=15,
        )
        ma = r_mer.stdout.splitlines()
        if not any("ich9-ahci" in a for a in ma) or any("aio=io_uring" in a for a in ma) or "-usbdevice" in ma:
            return False, f"Wrapper failed Meraki vMX AHCI/no-io_uring/no-tablet rewrite: {ma}"
        if os.path.isfile("/opt/qemu/share/qemu/OVMF.fd") and "/opt/qemu/share/qemu/OVMF.fd" not in ma:
            return False, f"Wrapper failed Meraki vMX OVMF.fd injection: {ma}"

        csr_old_dir = os.path.join(tmpdir, "csr_old_node")
        os.makedirs(csr_old_dir, exist_ok=True)
        r_csro = subprocess.run(
            [wcopy, "-nographic", "-cpu", "Nehalem",
             "-hda", "/opt/unetlab/addons/qemu/csr1000vng-17.03.08a/virtioa.qcow2"],
            cwd=csr_old_dir, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, check=True, timeout=15,
        )
        coa = r_csro.stdout.splitlines()
        if os.path.exists("/dev/kvm") and ("host,+invtsc,migratable=no" not in coa or not any("free-page-reporting=on" in a for a in coa)):
            return False, f"Wrapper failed CSR1000vng Nehalem->host+invtsc/FPR upgrade: {coa}"

        tcl_dir = os.path.join(tmpdir, "tcl_node")
        os.makedirs(tcl_dir, exist_ok=True)
        r_tcl = subprocess.run(
            [wcopy, "-vnc", ":21", "-usbdevice", "tablet", "-m", "2048", "-smp", "2",
             "-hda", "/opt/unetlab/addons/qemu/linux-server-tcl-17.0/virtioa.qcow2"],
            cwd=tcl_dir, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, check=True, timeout=15,
        )
        ta = r_tcl.stdout.splitlines()
        if "-usbdevice" in ta or ta[ta.index("-m") + 1] != "512" or "cpus=1,sockets=1,cores=1,threads=1" not in ta:
            return False, f"Wrapper failed linux-server-tcl micro tuning (512/1/no-tablet): {ta}"

        if os.path.exists("/dev/kvm"):
            r_wsrv_hv = subprocess.run(
                [wcopy, "-vnc", ":22", "-cpu", "host,+fsgsbase,hv_relaxed,hv_time",
                 "-hda", "/opt/unetlab/addons/qemu/winserver-S2012-R2-x64/virtioa.qcow2"],
                cwd=wsrv_dir, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, check=True, timeout=15,
            )
            wsa = " ".join(r_wsrv_hv.stdout.splitlines())
            for hvf in ("hv_reset", "hv_runtime", "hv_tlbflush", "hv_ipi", "hv_frequencies"):
                if hvf not in wsa:
                    return False, f"Wrapper missed Hyper-V enlightenment {hvf} on Windows: {wsa}"

    # Docker & nsenter CLI wrappers & diversions check (Bug 18 /node_shell.sh -u 0 & Bug 19 netns/eth0)
    dwrapper = "/usr/local/bin/pnet-docker-wrapper"
    if not os.path.isfile(dwrapper) or not os.access(dwrapper, os.X_OK):
        return False, f"{dwrapper} not found or not executable"
    with open(dwrapper, "r", encoding="utf-8", errors="ignore") as df:
        dsrc = df.read()
    if "_PNET_DOCKER_WRAPPED" not in dsrc:
        return False, f"{dwrapper} missing _PNET_DOCKER_WRAPPED guard"
    if os.path.isfile("/usr/bin/docker"):
        ok_dd, out_dd = run_cmd(["dpkg-divert", "--list", "/usr/bin/docker"])
        if not ok_dd or "docker.real" not in out_dd:
            return False, "/usr/bin/docker is not diverted to /usr/bin/docker.real"
        with open("/usr/bin/docker", "r", encoding="utf-8", errors="ignore") as df2:
            if df2.read() != dsrc:
                return False, "/usr/bin/docker is out of sync with /usr/local/bin/pnet-docker-wrapper"

    nwrapper = "/usr/local/bin/pnet-nsenter-wrapper"
    if not os.path.isfile(nwrapper) or not os.access(nwrapper, os.X_OK):
        return False, f"{nwrapper} not found or not executable"
    with open(nwrapper, "r", encoding="utf-8", errors="ignore") as nf:
        nsrc = nf.read()
    if "_PNET_NSENTER_WRAPPED" not in nsrc:
        return False, f"{nwrapper} missing _PNET_NSENTER_WRAPPED guard"
    if os.path.isfile("/usr/bin/nsenter"):
        ok_nd, out_nd = run_cmd(["dpkg-divert", "--list", "/usr/bin/nsenter"])
        if not ok_nd or "nsenter.real" not in out_nd:
            return False, "/usr/bin/nsenter is not diverted to /usr/bin/nsenter.real"
        with open("/usr/bin/nsenter", "r", encoding="utf-8", errors="ignore") as nf2:
            if nf2.read() != nsrc:
                return False, "/usr/bin/nsenter is out of sync with /usr/local/bin/pnet-nsenter-wrapper"

    with tempfile.TemporaryDirectory() as dtmp:
        dwcopy = os.path.join(dtmp, "docker")
        drcopy = os.path.join(dtmp, "docker.real")
        shutil.copy2(dwrapper, dwcopy)
        os.chmod(dwcopy, 0o755)
        with open(drcopy, "w", encoding="utf-8") as drf:
            drf.write("#!/bin/sh\nprintf '%s\\n' \"$@\"\n")
        os.chmod(drcopy, 0o755)
        r_ns = subprocess.run(
            [dwcopy, "-H=unix:///var/run/docker.sock", "exec", "splunk_n1", "chmod", "+x", "/node_shell.sh"],
            stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, check=True, timeout=10,
        )
        ns_args = r_ns.stdout.splitlines()
        if ns_args != ["-H=unix:///var/run/docker.sock", "exec", "-u", "0", "splunk_n1", "chmod", "+x", "/node_shell.sh"]:
            return False, f"Docker wrapper failed Bug 18 -u 0 injection: {ns_args}"
        r_ps = subprocess.run([dwcopy, "ps", "-q"], stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, check=True, timeout=10)
        if r_ps.stdout.splitlines() != ["ps", "-q"]:
            return False, f"Docker wrapper altered non-exec command: {r_ps.stdout.splitlines()}"

        nwcopy = os.path.join(dtmp, "nsenter")
        nrcopy = os.path.join(dtmp, "nsenter.real")
        nlog = os.path.join(dtmp, "nsenter.log")
        shutil.copy2(nwrapper, nwcopy)
        os.chmod(nwcopy, 0o755)
        with open(nrcopy, "w", encoding="utf-8") as nrf:
            nrf.write(
                f"#!/bin/sh\n"
                f"printf '%s\\n' \"$*\" >> '{nlog}'\n"
                f"case \"$*\" in *'link show dev eth0'*) echo '2: eth0@if3: <BROADCAST,MULTICAST,UP,LOWER_UP> mtu 1500';; esac\n"
            )
        os.chmod(nrcopy, 0o755)
        subprocess.run([nwcopy, "-t", "99999", "-n", "ip", "link", "set", "dev", "eth0", "name", "mgmt0"], check=True, timeout=10)
        logged = open(nlog, "r", encoding="utf-8").read().splitlines()
        if not any("link set dev eth0 down" in ln for ln in logged) or not any("link set dev mgmt0 up" in ln for ln in logged):
            return False, f"nsenter wrapper failed eth0 down->rename->up sequence: {logged}"

    # IOL KSM wrapper & diversion check
    iwrapper = "/usr/local/bin/pnet-iol-wrapper"
    if not os.path.isfile(iwrapper) or not os.access(iwrapper, os.X_OK):
        return False, f"{iwrapper} not found or not executable"
    with open(iwrapper, "r", encoding="utf-8", errors="ignore") as iwf:
        isrc = iwf.read()
    if "_PNET_IOL_WRAPPED" not in isrc or "ksm_merge_exec" not in isrc:
        return False, f"{iwrapper} missing _PNET_IOL_WRAPPED or ksm_merge_exec"
    if os.path.isfile("/opt/unetlab/wrappers/iol_wrapper"):
        ok_id, out_id = run_cmd(["dpkg-divert", "--list", "/opt/unetlab/wrappers/iol_wrapper"])
        if not ok_id or "iol_wrapper.real" not in out_id:
            return False, "/opt/unetlab/wrappers/iol_wrapper is not diverted to iol_wrapper.real"
        with open("/opt/unetlab/wrappers/iol_wrapper", "r", encoding="utf-8", errors="ignore") as iwf2:
            if iwf2.read() != isrc:
                return False, "/opt/unetlab/wrappers/iol_wrapper is out of sync with /usr/local/bin/pnet-iol-wrapper"

    return True, "QEMU, Docker, nsenter & IOL wrappers, dpkg-diversions (+invtsc, safe virtio, KSM, /node_shell.sh -u 0, eth0 bridge) verified"


def test_opt2_network_vhost_and_queues():
    """Test 2: Verify vhost-net acceleration and TAP queue rules."""
    ok, lsmod_out = run_cmd(["lsmod"])
    if not ok or "vhost_net" not in lsmod_out:
        return False, "Kernel module vhost_net is not loaded"

    udev_rule = "/etc/udev/rules.d/99-pnet-tap.rules"
    if not os.path.isfile(udev_rule):
        return False, "99-pnet-tap.rules not found"
    with open(udev_rule, "r", encoding="utf-8", errors="ignore") as f:
        if "10000" not in f.read():
            return False, "tx_queue_len 10000 not set in 99-pnet-tap.rules"
    return True, "vhost_net loaded and txqueuelen=10000 rule active"


def test_opt3_ksm_static_zero_pages():
    """Test 3: Verify 8.4.x native static KSM tuning and Zero Page Deduplication."""
    advisor_file = "/sys/kernel/mm/ksm/advisor_mode"
    if os.path.isfile(advisor_file):
        with open(advisor_file, "r", encoding="utf-8") as f:
            mode = f.read().strip()
        if "[none]" not in mode:
            return False, f"KSM advisor_mode is '{mode}', expected '[none]' for high-speed static mode"

    pages_file = "/sys/kernel/mm/ksm/pages_to_scan"
    if not os.path.isfile(pages_file):
        return False, "KSM sysfs pages_to_scan not available"
    with open(pages_file, "r", encoding="utf-8") as f:
        pages = int(f.read().strip())
    if pages < 2000:
        return False, f"KSM pages_to_scan={pages}, expected >= 2000"

    zero_pages_file = "/sys/kernel/mm/ksm/use_zero_pages"
    if os.path.isfile(zero_pages_file):
        with open(zero_pages_file, "r", encoding="utf-8") as f:
            zp = f.read().strip()
        if zp != "1":
            return False, f"use_zero_pages is {zp}, expected 1"

    burst_py = "/usr/local/sbin/pnet-ksm-burst.py"
    if not os.path.isfile(burst_py) or not os.access(burst_py, os.X_OK):
        return False, f"Missing or non-executable {burst_py}"
    if not os.path.isfile("/etc/tmpfiles.d/pnet-ksm-burst.conf"):
        return False, "Missing /etc/tmpfiles.d/pnet-ksm-burst.conf"
    if not os.path.exists("/run/pnetlab/ksm-burst/trigger"):
        return False, "Missing /run/pnetlab/ksm-burst/trigger"
    ok_bp, _ = run_cmd(["systemctl", "is-active", "pnet-ksm-burst.path"])
    if not ok_bp:
        return False, "pnet-ksm-burst.path is not active"
    wrapper = "/usr/local/bin/pnet-qemu-wrapper"
    if os.path.isfile(wrapper):
        with open(wrapper, "r", encoding="utf-8", errors="ignore") as wf:
            if "ksm-burst/trigger" not in wf.read():
                return False, "pnet-qemu-wrapper missing ksm-burst/trigger signal"
    ksm_tune = "/opt/unetlab/scripts/pnetlab-ksm-tune.sh"
    if os.path.isfile(ksm_tune):
        with open(ksm_tune, "r", encoding="utf-8", errors="ignore") as kf:
            if "/addons/iol/bin/" not in kf.read():
                return False, f"{ksm_tune} qemu_count() missing /addons/iol/bin/ IOL counting"
    return True, f"8.4.x KSM static + boot-burst + IOL gate active (pages_to_scan={pages}, use_zero_pages=1)"


def _get_host_role():
    role_conf = "/etc/pnetlab/role.conf"
    if os.path.isfile(role_conf):
        try:
            with open(role_conf, "r", encoding="utf-8", errors="ignore") as f:
                if re.search(r"(?im)^[ \t]*role[ \t]*=[ \t]*satellite\b", f.read()):
                    return "satellite"
        except Exception:
            pass
    return "master"


def test_opt5_automated_ingestion_watcher():
    """Test 5: Verify /usr/local/bin/pnet-sanitize-labs.py, role-gated watcher/timer, and IOSv e1000 preservation."""
    role = _get_host_role()
    ok, out = run_cmd(["systemctl", "is-active", "pnet-lab-sanitizer.path"])
    ok_t, out_t = run_cmd(["systemctl", "is-active", "pnet-lab-sanitizer.timer"])
    if role == "master":
        if not ok or out != "active":
            return False, f"pnet-lab-sanitizer.path is {out} on master"
        if not ok_t or out_t != "active":
            return False, f"pnet-lab-sanitizer.timer is {out_t} on master"
    else:
        if out == "active" or out_t == "active":
            return False, f"pnet-lab-sanitizer units should be disabled on satellite (path={out}, timer={out_t})"

    for stale_san in ("/usr/local/bin/sanitize-labs.py", "/opt/unetlab/scripts/sanitize-labs.py"):
        if os.path.exists(stale_san):
            return False, f"Obsolete duplicate {stale_san} still present"

    sanitizer_py = "/usr/local/bin/pnet-sanitize-labs.py"
    if not os.path.isfile(sanitizer_py):
        return False, f"Deployed sanitizer not found at {sanitizer_py}"
    norm_py = "/usr/local/bin/pnet-vios-config-normalize.py"
    if not os.path.isfile(norm_py) or not os.access(norm_py, os.X_OK):
        return False, f"IOSv normalizer missing or not executable at {norm_py}"

    sample_dcsw_cfg = (
        "hostname DCSW-TEST\n!\n"
        "interface GigabitEthernet0/0\n no ip address\n shutdown\n!\n"
        "interface GigabitEthernet0/2\n ip address 192.168.20.1 255.255.255.252\n duplex auto\n!\nend\n"
    )
    sample_b64 = base64.b64encode(sample_dcsw_cfg.encode("utf-8")).decode("ascii")

    mock_xml = f"""<?xml version="1.0" encoding="utf-8"?>
<lab id="test-mock-uuid" name="test-mock" version="1">
  <topology>
    <nodes>
      <node id="1" name="Router1" type="qemu" template="csr1000v" cpulimit="0" qemu_nic="e1000" qemu_version="2.4.0"/>
      <node id="2" name="IOSv1" type="qemu" template="vios" cpulimit="0" qemu_nic="e1000" qemu_version="2.4.0" ram="512" ethernet="15" config="1" config_data="{sample_b64}"/>
      <node id="3" name="IOSvBad" type="qemu" template="vios" cpulimit="1" qemu_nic="virtio-net-pci" config="1"/>
      <node id="4" name="IOSvL2Bad" type="qemu" template="viosl2" cpulimit="1" qemu_nic="virtio-net-pci"/>
      <node id="5" name="PFE1" type="qemu" template="vqfxpfe" cpulimit="0" qemu_nic="e1000"/>
      <node id="6" name="Manager1" type="qemu" template="catmanager" cpulimit="1" qemu_nic="virtio-net-pci"/>
    </nodes>
  </topology>
  <objects>
    <configs>
      <config id="3">{sample_b64}</config>
    </configs>
  </objects>
</lab>"""
    with tempfile.TemporaryDirectory() as tmpdir:
        mock_lab = os.path.join(tmpdir, "test-sanitizer-mock.unl")
        cached_lab = os.path.join(tmpdir, "test-sanitizer-cached.unl")
        mock_cache = os.path.join(tmpdir, "cache.json")
        with open(mock_lab, "w", encoding="utf-8") as f:
            f.write(mock_xml)
        with open(cached_lab, "w", encoding="utf-8") as f:
            f.write(mock_xml)
        # Pre-seed stale cache (older schema without v=3) so sanitizer upgrades it safely once
        import json as _json
        st_c = os.stat(cached_lab)
        with open(mock_cache, "w", encoding="utf-8") as cf:
            _json.dump({os.path.abspath(cached_lab): {"mtime": st_c.st_mtime, "size": st_c.st_size, "cfg_sig": "", "v": 2}}, cf)

        ok_san, err_san = run_cmd([sys.executable, sanitizer_py, "--no-backup", "--cache-file", mock_cache, tmpdir])
        if not ok_san:
            return False, f"Sanitizer execution failed: {err_san}"
        import xml.etree.ElementTree as ET
        for check_path in (mock_lab, cached_lab):
            with open(check_path, "r", encoding="utf-8") as f:
                sroot = ET.fromstring(f.read())
            by_id = {n.get("id"): n for n in sroot.findall(".//node")}
            if "1" not in by_id or by_id["1"].get("qemu_nic") != "virtio-net-pci" or by_id["1"].get("cpulimit") != "0" or by_id["1"].get("qemu_version") != "2.4.0":
                return False, f"{check_path}: csr1000v failed virtio upgrade or cpulimit/qemu_version preservation"
            if by_id["2"].get("ram") != "768":
                return False, f"{check_path}: node 2 high-NIC IOSv failed ram>=768 floor ({by_id['2'].get('ram')})"
            if by_id["5"].get("qemu_nic") != "e1000":
                return False, f"{check_path}: vqfxpfe wrongfully upgraded off e1000"
            if "6" not in by_id or by_id["6"].get("cpulimit") != "0":
                return False, f"{check_path}: catmanager failed cpulimit 1->0 unthrottle heal"
            for vid in ("2", "3", "4"):
                if vid not in by_id or by_id[vid].get("qemu_nic") != "e1000":
                    return False, f"{check_path}: node {vid} failed IOSv/IOSvL2 e1000 preservation/reverse-heal"
            dec_2 = base64.b64decode(by_id["2"].get("config_data") or "").decode("utf-8", "ignore")
            cfg_3_el = next((c for c in sroot.findall(".//config") if c.get("id") == "3"), None)
            dec_3 = base64.b64decode((cfg_3_el.text if cfg_3_el is not None else "") or "").decode("utf-8", "ignore")
            for tag, dcfg in (("node2 config_data", dec_2), ("node3 <config>", dec_3)):
                if "ip address 192.168.20.1 255.255.255.252\n duplex auto\n no shutdown" not in dcfg:
                    return False, f"{check_path}: {tag} missing injected 'no shutdown' on Gi0/2"
                if "GigabitEthernet0/0\n no ip address\n shutdown\n" not in dcfg:
                    return False, f"{check_path}: {tag} failed to preserve explicit shutdown on Gi0/0"
        return True, f"Role={role} sanitizer ok; safe virtio, cpulimit/version preserved, IOSv high-NIC RAM/e1000 healed"


def test_opt6_arp_neighbor_table_scale():
    """Test 6: Verify ARP / Neighbor table scale thresholds (gc_thresh3=8192)."""
    ok, out = run_cmd(["sysctl", "-n", "net.ipv4.neigh.default.gc_thresh3"])
    if not ok or out != "8192":
        return False, f"net.ipv4.neigh.default.gc_thresh3 is {out}, expected 8192"
    ok, out6 = run_cmd(["sysctl", "-n", "net.ipv6.neigh.default.gc_thresh3"])
    if not ok or out6 != "8192":
        return False, f"net.ipv6.neigh.default.gc_thresh3 is {out6}, expected 8192"
    return True, "Neighbor GC thresholds set to 1024/4096/8192 (prevents ARP overflow)"


def test_opt7_vfs_cache_retention():
    """Test 7: Verify VFS inode cache retention (vfs_cache_pressure=50) and 8.4.x swappiness (<=10)."""
    ok, out = run_cmd(["sysctl", "-n", "vm.vfs_cache_pressure"])
    if not ok or out != "50":
        return False, f"vm.vfs_cache_pressure is {out}, expected 50"
    ok_s, sw = run_cmd(["sysctl", "-n", "vm.swappiness"])
    if not ok_s or int(sw or 999) > 10:
        return False, f"vm.swappiness is {sw}, expected <= 10 (8.4.x 99-pnetlab-perf.conf)"

    t0 = time.time()
    count = 0
    for _, _, files in os.walk("/opt/unetlab/labs"):
        count += len([f for f in files if f.endswith(".unl")])
    dur_ms = (time.time() - t0) * 1000
    return True, f"vfs_cache_pressure=50, swappiness={sw} active; walked {count} labs in {dur_ms:.1f}ms"


def test_opt8_guacamole_console():
    """Test 8: Verify Guacamole daemon running and ready for low-latency serial consoles."""
    ok, out = run_cmd(["systemctl", "is-active", "guacd"])
    if not ok or out != "active":
        return False, f"guacd service is {out}"
    return True, "guacd service active and listening for serial websocket consoles"


def test_opt9_engine_database_and_perms():
    """Test 9: Verify SQLite engine DB health & strict www-data ownership (including WAL/SHM)."""
    sqlite_db = "/var/lib/pnetlab/db/pnetlab.db"
    if not os.path.exists(sqlite_db):
        return False, f"{sqlite_db} not found"

    for suffix in ("", "-wal", "-shm"):
        p = sqlite_db + suffix
        if os.path.exists(p):
            st = os.stat(p)
            owner = pwd.getpwuid(st.st_uid).pw_name
            if owner != "www-data":
                return False, f"{p} is owned by '{owner}' instead of www-data (risks read-only DB lockout)"
    try:
        import sqlite3
        with sqlite3.connect(f"file:{sqlite_db}?mode=ro", uri=True, timeout=2) as conn:
            cnt = conn.execute("SELECT COUNT(*) FROM users;").fetchone()[0]
        return True, f"SQLite active ({cnt} users), www-data owns db + WAL/SHM cleanly"
    except Exception as e:
        return False, f"SQLite query failed: {e}"


def test_opt10_docker_logging_and_storage():
    """Test 10: Verify Docker daemon uses local log driver and overlay2 storage."""
    ok, driver = run_cmd(["docker", "info", "--format", "{{.LoggingDriver}}"])
    if not ok or driver != "local":
        return False, f"Docker logging driver is {driver}, expected local"
    ok, storage = run_cmd(["docker", "info", "--format", "{{.Driver}}"])
    if not ok or storage != "overlay2":
        return False, f"Docker storage driver is {storage}, expected overlay2"
    return True, f"Docker log-driver={driver} and storage-driver={storage} confirmed"


def test_opt11_clean_udev_and_initramfs():
    """Test 11: Verify legacy udev rules are diverted/removed and purged from initramfs."""
    for bad_rule in ("/etc/udev/rules.d/70-eve-nicorder-net.rules", "/etc/udev/rules.d/70-eve-primary-net.rules"):
        if os.path.exists(bad_rule):
            return False, f"Stale rule {bad_rule} still present on disk"

    for img in glob.glob("/boot/initrd.img-*"):
        kver = os.path.basename(img).removeprefix("initrd.img-")
        if not os.path.isdir(f"/lib/modules/{kver}"):
            continue
        ok, out = run_cmd(["lsinitramfs", img])
        if ok and ("70-eve-nicorder-net.rules" in out or "70-eve-primary-net.rules" in out):
            return False, f"Stale udev rules trapped in {img}"

    return True, "Legacy EVE udev rules absent/diverted and purged from all kernel initramfs images"


def test_opt13_sysctl_hosts_networkd_dracut():
    """Test 13: Verify zz-pnetlab-qemu.conf, halt_poll_ns=0, netdev, THP, hosts, host-tune, and initramfs."""
    zz_sysctl = "/etc/sysctl.d/zz-pnetlab-qemu.conf"
    if not os.path.isfile(zz_sysctl):
        return False, f"Required sysctl config {zz_sysctl} is missing"
    if os.path.exists("/etc/sysctl.d/99-pnetlab-qemu.conf"):
        return False, "Stale /etc/sysctl.d/99-pnetlab-qemu.conf still exists"
    with open(zz_sysctl, "r", encoding="utf-8") as f:
        if "vm.transparent_hugepage" in f.read():
            return False, f"Invalid vm.transparent_hugepage found in {zz_sysctl}"

    ok_w, watches = run_cmd(["sysctl", "-n", "fs.inotify.max_user_watches"])
    if not ok_w or int(watches or 0) < 1048576:
        return False, f"fs.inotify.max_user_watches is {watches}, expected >= 1048576"

    halt_file = "/sys/module/kvm/parameters/halt_poll_ns"
    if os.path.isfile(halt_file):
        with open(halt_file, "r", encoding="utf-8") as f:
            hp = f.read().strip()
        if hp != "0":
            return False, f"kvm halt_poll_ns is {hp}, expected 0"

    ok_grp, _ = run_cmd(["getent", "group", "netdev"])
    if not ok_grp:
        return False, "System group 'netdev' missing"

    if os.path.isfile("/etc/hosts"):
        with open("/etc/hosts", "r", encoding="utf-8", errors="ignore") as f:
            for line in f:
                if re.search(r"(?<!\S)[a-zA-Z0-9_-]+\.\.(?=\s|$)", line):
                    return False, f"Invalid double-dot hostname found in /etc/hosts: {line.strip()}"

    thp_sys = "/sys/kernel/mm/transparent_hugepage/enabled"
    if os.path.isfile(thp_sys):
        with open(thp_sys, "r", encoding="utf-8") as f:
            if "[never]" not in f.read():
                return False, "Transparent Huge Pages is not set to [never]"
    thp_dropin = "/etc/systemd/system/pnetlab-perf.service.d/99-thp-never.conf"
    if os.path.isfile("/usr/lib/systemd/system/pnetlab-perf.service") and not os.path.isfile(thp_dropin):
        return False, f"Missing {thp_dropin} override to prevent boot reset to [madvise]"

    for unit in ("systemd-networkd.socket", "systemd-networkd-resolve-hook.socket", "systemd-networkd-varlink.socket", "systemd-networkd.service"):
        unit_link = f"/etc/systemd/system/{unit}"
        if os.path.exists(f"/usr/lib/systemd/system/{unit}") or os.path.exists(f"/lib/systemd/system/{unit}"):
            if not os.path.islink(unit_link) or os.readlink(unit_link) != "/dev/null":
                return False, f"{unit} is not masked in /etc/systemd/system/"

    if os.path.isdir("/etc/dracut.conf.d"):
        dracut_conf = "/etc/dracut.conf.d/10-pnetlab-local-boot.conf"
        if not os.path.isfile(dracut_conf):
            return False, f"{dracut_conf} missing"
        with open(dracut_conf, "r", encoding="utf-8", errors="replace") as f:
            dc = f.read()
        if "systemd-networkd" not in dc or "copymods" not in dc:
            return False, "Dracut config missing systemd-networkd / copymods omission"
        mod_clean = "/usr/lib/dracut/modules.d/99pnetlabclean/module-setup.sh"
        if not os.path.isfile(mod_clean):
            return False, f"Dracut module {mod_clean} missing"

    running_kver = subprocess.run(["uname", "-r"], capture_output=True, text=True).stdout.strip()
    active_initrd = f"/boot/initrd.img-{running_kver}"
    if os.path.isfile(active_initrd) and shutil.which("lsinitramfs"):
        proc = subprocess.run(["lsinitramfs", active_initrd], capture_output=True, text=True)
        for bad_item in ("systemd-networkd-resolve-hook.socket", "parse-copymods.sh", "80-ifupdown.rules"):
            if bad_item in proc.stdout:
                return False, f"Active initramfs {active_initrd} still contains {bad_item}"

    if shutil.which("pnetlab-host-tune"):
        ok_ht, ht_out = run_cmd(["pnetlab-host-tune", "plan"])
        if "changed outside host-tune" in ht_out:
            return False, f"pnetlab-host-tune conflict detected: {ht_out}"

    return True, "zz-pnetlab-qemu, halt_poll_ns=0, netdev, THP, networkd masks, host-tune & initramfs verified"


def test_opt14_selfheal_and_webd_patches():
    """Test 14: Verify Solution 1 post-upgrade self-healing and binary/UI patch checks."""
    selfheal = "/usr/local/sbin/pnet-azam-selfheal"
    if not os.path.isfile(selfheal) or not os.access(selfheal, os.X_OK):
        return False, f"{selfheal} missing or not executable"
    if not os.path.isfile("/etc/apt/apt.conf.d/99-pnetlab-azam-patches"):
        return False, "/etc/apt/apt.conf.d/99-pnetlab-azam-patches missing"
    ok_p, out_p = run_cmd(["systemctl", "is-active", "pnet-azam-postupgrade.path"])
    if not ok_p or out_p != "active":
        return False, f"pnet-azam-postupgrade.path is {out_p}"
    if not os.path.isfile("/usr/local/lib/pnet-azam-patches/apply-fixes.py"):
        return False, "/usr/local/lib/pnet-azam-patches/apply-fixes.py missing"

    for script_name in ("patch-path-validator.py", "patch-export-limits.py", "patch-webd-sqlite.py"):
        sp = os.path.join("/usr/local/lib/pnet-azam-patches/scripts", script_name)
        if os.path.isfile(sp) and os.path.isfile("/usr/sbin/pnetlab-webd"):
            ok_s, out_s = run_cmd([sys.executable, sp, "--check"])
            if not ok_s:
                return False, f"{script_name} --check failed: {out_s}"

    for lab_js_patch in ("patch-console-names.py", "patch-canvas-fitview.py", "patch-deco-styles.py"):
        pcn = os.path.join("/usr/local/lib/pnet-azam-patches/scripts", lab_js_patch)
        if os.path.isfile(pcn) and glob.glob("/opt/unetlab/html/themes/*/islands/js/lab-shell.*.js"):
            ok_pcn, out_pcn = run_cmd([sys.executable, pcn, "--check"])
            if not ok_pcn:
                return False, f"{lab_js_patch} --check failed: {out_pcn}"

    pndp = os.path.join("/usr/local/lib/pnet-azam-patches/scripts", "patch-netdevops-proxy.py")
    if os.path.isfile(pndp) and shutil.which("docker"):
        ok_pndp, out_pndp = run_cmd([sys.executable, pndp, "--check"], timeout=60)
        if not ok_pndp:
            return False, f"patch-netdevops-proxy.py --check failed: {out_pndp}"

    with open(selfheal, "r", encoding="utf-8", errors="ignore") as f:
        sh_src = f.read()
    for token in ("lvm2", "apport", "/etc/lvm/lvm.conf", "/etc/default/apport", "/opt/unetlab/scripts/pnet-satellite-join", "THM_IDX_SHA", "LAB_SHELL_SHA", "viosl2.yml", "SDWAN_YML_SHA", "config_vtedge.py", "DOCKERWRAP_SHA", "NSENTERWRAP_SHA", "IOURC_SHA"):
        if token not in sh_src:
            return False, f"{selfheal} fingerprint missing '{token}'"

    apply_sh = "/usr/local/lib/pnet-azam-patches/apply-fixes.sh"
    if os.path.isfile(apply_sh):
        with open(apply_sh, "r", encoding="utf-8", errors="ignore") as f:
            apply_src = f.read()
        if "${PY_ARGS[@]:-}" in apply_src or "${OPT_ARGS[@]:-}" in apply_src:
            return False, f"{apply_sh} contains unsafe set -u empty array expansion"

    return True, "Solution 1 self-healing (.path + APT hook + UI FitView/console + ELF checks) verified"


def test_opt15_ssh_pam_and_rrsync_wrapper():
    """Test 15: Verify SSH PAM backdoor removal and locking pnet-rrsync cluster sync wrapper."""
    if os.path.exists("/usr/local/bin/pnet_auth_fallback.sh"):
        return False, "Unauthorized /usr/local/bin/pnet_auth_fallback.sh still present"
    if os.path.isfile("/etc/pam.d/sshd"):
        with open("/etc/pam.d/sshd", "r", encoding="utf-8", errors="ignore") as f:
            if "pnet_auth_fallback" in f.read():
                return False, "/etc/pam.d/sshd still invokes pnet_auth_fallback.sh"

    rrsync_wrap = "/usr/local/sbin/pnet-rrsync"
    if not os.path.isfile(rrsync_wrap) or not os.access(rrsync_wrap, os.X_OK):
        return False, f"{rrsync_wrap} missing or not executable"

    sat_join = "/opt/unetlab/scripts/pnet-satellite-join"
    if os.path.isfile(sat_join):
        with open(sat_join, "r", encoding="utf-8", errors="ignore") as f:
            sj = f.read()
        if "/usr/local/sbin/pnet-rrsync" not in sj:
            return False, f"{sat_join} does not reference /usr/local/sbin/pnet-rrsync"
        if "/usr/local/sbin/pnet-azam-selfheal" not in sj:
            return False, f"{sat_join} missing post-join pnet-azam-selfheal --force hook"

    if _get_host_role() == "satellite" and os.path.isfile("/root/.ssh/authorized_keys"):
        with open("/root/.ssh/authorized_keys", "r", encoding="utf-8", errors="ignore") as f:
            for ln in f:
                if "pnetlab-cluster" in ln and "/usr/local/sbin/pnet-rrsync" not in ln:
                    return False, "Satellite authorized_keys cluster entry does not use /usr/local/sbin/pnet-rrsync"

    return True, "SSH PAM clean (fallback removed) and locking pnet-rrsync wrapper active"


def test_opt16_lvm_nbd_isolation_and_role_hygiene():
    """Test 16: Verify LVM excludes /dev/nbd*, no stuck guest VGs, and satellite apache2 disabled."""
    lvm_conf = "/etc/lvm/lvm.conf"
    if os.path.isfile(lvm_conf):
        with open(lvm_conf, "r", encoding="utf-8", errors="ignore") as f:
            active_filters = [
                ln.strip() for ln in f
                if not ln.lstrip().startswith("#") and re.match(r"^\s*global_filter\s*=", ln)
            ]
        if not any(("r|^/dev/nbd" in ln or "r|/dev/nbd" in ln) and "a|.*|" not in ln for ln in active_filters):
            return False, "/etc/lvm/lvm.conf missing active global_filter rejecting /dev/nbd* (without overriding a|.*|)"

    ok_dm, dm_out = run_cmd(["dmsetup", "ls"])
    if ok_dm and "vg--db--vda" in dm_out:
        return False, "Stale guest device-mapper volumes (vg--db--vda) still active"

    if _get_host_role() == "satellite":
        _, act_ap = run_cmd(["systemctl", "is-active", "apache2"])
        _, ena_ap = run_cmd(["systemctl", "is-enabled", "apache2"])
        if act_ap == "active" or ena_ap == "enabled":
            return False, f"Unused apache2 is still {act_ap}/{ena_ap} on satellite role"

    return True, "LVM global_filter blocks /dev/nbd*, zero stale guest dm maps, role services clean"


def test_opt17_boot_coredump_apport_ovfstartup():
    """Test 17: Verify boot coredump/apport hygiene and ovfstartup.sh cgroup v2 guards."""
    if not os.path.isfile("/etc/sysctl.d/05-pnetlab-coredump.conf"):
        return False, "/etc/sysctl.d/05-pnetlab-coredump.conf missing"
    ok_s, suid_val = run_cmd(["sysctl", "-n", "fs.suid_dumpable"])
    if not ok_s or suid_val != "0":
        return False, f"fs.suid_dumpable is '{suid_val}', expected '0'"

    if os.path.isfile("/etc/default/apport"):
        with open("/etc/default/apport", "r", encoding="utf-8", errors="ignore") as f:
            if re.search(r"(?m)^\s*enabled\s*=\s*1\b", f.read()):
                return False, "/etc/default/apport still has enabled=1"
    _, act_ap = run_cmd(["systemctl", "is-active", "apport.service"])
    if act_ap == "active":
        return False, "apport.service is still active"

    ovf = "/opt/ovf/ovfstartup.sh"
    if os.path.isfile(ovf):
        with open(ovf, "r", encoding="utf-8", errors="ignore") as f:
            txt = f.read()
        if re.search(r'(?m)^echo "/opt/unetlab/scripts/remove-empty-(?:cpu|memory)-cgroup\.sh"', txt):
            return False, f"{ovf} still has unguarded cgroup v1 release_agent writes"

    return True, "Boot fs.suid_dumpable=0, apport masked/disabled, and ovfstartup.sh cgroup v2 guards verified"


def test_opt18_vios_noshut_and_config_scripts():
    """Test 18a: Verify IOSv no-shutdown normalization across createdosdisk, config_scripts, and selfheal."""
    stage = "/usr/local/lib/pnet-azam-patches"
    expected_pairs = [
        (f"{stage}/scripts/vios_config_normalizer.py", "/usr/local/bin/pnet-vios-config-normalize.py"),
        (f"{stage}/overlays/createdosdisk.sh", "/opt/unetlab/scripts/createdosdisk.sh"),
        (f"{stage}/overlays/createdosdisk_vios.sh", "/opt/unetlab/scripts/createdosdisk_vios.sh"),
        (f"{stage}/overlays/config_vios.py", "/opt/unetlab/config_scripts/config_vios.py"),
        (f"{stage}/overlays/config_viosl2.py", "/opt/unetlab/config_scripts/config_viosl2.py"),
        (f"{stage}/overlays/config_asav.py", "/opt/unetlab/config_scripts/config_asav.py"),
    ]
    for src, dst in expected_pairs:
        if not os.path.isfile(dst) or not os.access(dst, os.X_OK):
            return False, f"Missing or non-executable deployed script: {dst}"
        if os.path.isfile(src):
            with open(src, "rb") as f1, open(dst, "rb") as f2:
                if f1.read() != f2.read():
                    return False, f"{dst} is out of sync with {src}"
        if dst.endswith(".py"):
            ok_c, err_c = run_cmd([sys.executable, "-m", "py_compile", dst])
            if not ok_c:
                return False, f"py_compile failed for {dst}: {err_c}"

    with open("/opt/unetlab/config_scripts/config_vios.py", "r", encoding="utf-8", errors="ignore") as f:
        cv = f.read()
    if "ANY exec prompt" not in cv or "verify_and_fallback_config_put" not in cv:
        return False, "config_vios.py missing required exec-prompt or shared fallback markers"

    with open("/opt/unetlab/config_scripts/config_asav.py", "r", encoding="utf-8", errors="ignore") as f:
        ca = f.read()
    if "Repeat Password:" not in ca or "def config_put(handler):" not in ca:
        return False, "config_asav.py missing ASAv 9.24 Repeat Password or config_put Day-0 ISO handler"

    with open("/usr/local/sbin/pnet-azam-selfheal", "r", encoding="utf-8", errors="ignore") as f:
        sh = f.read()
    for token in ("createdosdisk.sh", "config_vios.py", "config_viosl2.py", "pnet-vios-config-normalize.py"):
        if token not in sh:
            return False, f"pnet-azam-selfheal missing fingerprint token '{token}'"

    spec = importlib.util.spec_from_file_location("pnet_vios_norm", "/usr/local/bin/pnet-vios-config-normalize.py")
    norm = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(norm)

    with open("/usr/local/bin/pnet-vios-config-normalize.py", "r", encoding="utf-8", errors="ignore") as f:
        norm_src = f.read()
    if not hasattr(norm, "_save_and_verify_nvram") or "write memory" not in norm_src or "copy running-config startup-config" in norm_src:
        return False, "pnet-vios-config-normalize.py missing non-interactive write memory / NVRAM verification guard"

    sample = (
        "hostname R1\n!\n"
        "interface GigabitEthernet0/0\n no ip address\n shutdown\n!\n"
        "interface GigabitEthernet0/1\n no ip address\n duplex auto\n!\n"
        "interface GigabitEthernet0/1.10\n encapsulation dot1Q 10\n ip address 10.1.10.1 255.255.255.0\n!\n"
        "interface GigabitEthernet0/2\n no ip address\n ipv6 address 2001:db8::1/64\n!\n"
        "interface GigabitEthernet0/3\n ip address 192.168.1.1 255.255.255.0\n!\n"
        "end\n"
    )
    out = norm.ensure_vios_no_shutdown(sample)
    if "GigabitEthernet0/0\n no ip address\n shutdown\n" not in out:
        return False, "Normalizer altered explicitly shut GigabitEthernet0/0"
    for active in ("GigabitEthernet0/1", "GigabitEthernet0/2", "GigabitEthernet0/3"):
        if not re.search(rf"interface {active}\n(?: .*\n)*? no shutdown\n", out):
            return False, f"Normalizer missed injecting 'no shutdown' on {active}"

    blank_stub = "hostname Router\ninterface GigabitEthernet0/0\n no ip address\n!\n"
    if norm.ensure_vios_no_shutdown(blank_stub) != blank_stub:
        return False, "Normalizer altered unconfigured blank stub interface"
    nxos_cfg = "version 10.2(3) Bios:version\nvdc OOB-MGMT id 1\ninterface Ethernet1/1\n switchport access vlan 10\n!\n"
    if norm.ensure_vios_no_shutdown(nxos_cfg) != nxos_cfg:
        return False, "Normalizer altered NX-OS config"

    # Runtime createdosdisk.sh test on vios (YAML + YAML-less qcow2) vs viosl2 exclusion
    if os.path.isfile("/opt/unetlab/scripts/minidisk.bz2") and shutil.which("mtype"):
        with tempfile.TemporaryDirectory() as tmpdir:
            for label, kind in (("vios_yaml", "yaml"), ("vios_noyaml", "qcow"), ("vios_l2", "l2")):
                ndir = os.path.join(tmpdir, label)
                os.makedirs(ndir, exist_ok=True)
                cfg_in = "hostname TEST\ninterface GigabitEthernet0/2\n ip address 10.0.0.1 255.255.255.0\n!\n"
                with open(os.path.join(ndir, "ios_config.txt"), "w", encoding="utf-8") as cf:
                    cf.write(cfg_in)
                if kind == "yaml":
                    open(os.path.join(ndir, "vios-15.9.3-M10.yaml"), "w").close()
                elif kind == "qcow":
                    with open(os.path.join(ndir, "virtioa.qcow2"), "wb") as qf:
                        qf.write(b"QFI\xfb\x00\x00\x00\x03" + b"/opt/unetlab/addons/qemu/vios-15.9.3-M12/virtioa.qcow2".ljust(256, b"\x00"))
                else:
                    open(os.path.join(ndir, "viosl2-2020.yaml"), "w").close()
                subprocess.run(["/opt/unetlab/scripts/createdosdisk.sh", ndir], stdout=subprocess.PIPE, stderr=subprocess.PIPE, check=True, timeout=15)
                mt = subprocess.run(["mtype", "-i", os.path.join(ndir, "minidisk"), "::/ios_config.txt"], stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, check=True, timeout=10)
                if kind in ("yaml", "qcow") and "no shutdown" not in mt.stdout:
                    return False, f"createdosdisk.sh did not inject 'no shutdown' for {label}"
                if kind == "l2" and "no shutdown" in mt.stdout:
                    return False, "createdosdisk.sh unexpectedly altered viosl2 ios_config.txt"

    # Verify all config_*.py & wrconf_*.py scripts guard against unbounded EOF spin in while loops
    # and compile with zero Python 3.12+ SyntaxWarnings.
    import ast as _ast, warnings as _warn
    for cfg_p in sorted(
        glob.glob("/opt/unetlab/config_scripts/config_*.py")
        + glob.glob("/opt/unetlab/config_scripts/wrconf_*.py")
    ):
        with open(cfg_p, "r", encoding="utf-8", errors="ignore") as f:
            csrc = f.read()
        with _warn.catch_warnings(record=True) as wlist:
            _warn.simplefilter("always", SyntaxWarning)
            compile(csrc, cfg_p, "exec")
            if wlist:
                return False, f"{cfg_p} emits SyntaxWarning: {wlist[0].message}"
        if "pexpect" in csrc:
            def _is_neg_one(expr):
                return (
                    isinstance(expr, _ast.UnaryOp)
                    and isinstance(expr.op, _ast.USub)
                    and isinstance(expr.operand, _ast.Constant)
                    and expr.operand.value == 1
                )

            def _loop_neg_one_var(test_node):
                if isinstance(test_node, _ast.Compare) and isinstance(test_node.left, _ast.Name) and len(test_node.ops) == 1 and len(test_node.comparators) == 1:
                    op, comp = test_node.ops[0], test_node.comparators[0]
                    if isinstance(op, _ast.Eq) and _is_neg_one(comp):
                        return test_node.left.id
                    if isinstance(op, _ast.In) and isinstance(comp, (_ast.Tuple, _ast.List, _ast.Set)) and any(_is_neg_one(e) for e in comp.elts):
                        return test_node.left.id
                return None

            def _iter_loop_tries(stmts):
                for st in stmts:
                    if isinstance(st, (_ast.FunctionDef, _ast.AsyncFunctionDef, _ast.ClassDef, _ast.While)):
                        continue
                    if isinstance(st, _ast.Try):
                        yield st
                    for attr in ("body", "orelse", "finalbody"):
                        sub = getattr(st, attr, None)
                        if isinstance(sub, list) and sub and isinstance(sub[0], _ast.stmt):
                            yield from _iter_loop_tries(sub)

            def _handler_exits_loop(handler):
                def _walk_exit(stmts, in_nested_loop=False):
                    for s in stmts:
                        if isinstance(s, (_ast.Return, _ast.Raise)):
                            return True
                        if isinstance(s, _ast.Break) and not in_nested_loop:
                            return True
                        if isinstance(s, (_ast.FunctionDef, _ast.AsyncFunctionDef, _ast.ClassDef)):
                            continue
                        nl = in_nested_loop or isinstance(s, (_ast.For, _ast.AsyncFor, _ast.While))
                        for attr in ("body", "orelse", "finalbody"):
                            sub = getattr(s, attr, None)
                            if isinstance(sub, list) and sub and isinstance(sub[0], _ast.stmt) and _walk_exit(sub, nl):
                                return True
                    return False

                return _walk_exit(handler.body)

            def _handler_resets_var(handler, vname):
                return any(
                    isinstance(b, _ast.Assign)
                    and any(isinstance(t, _ast.Name) and t.id == vname for t in b.targets)
                    and _is_neg_one(b.value)
                    for b in handler.body
                )

            tree = _ast.parse(csrc, filename=cfg_p)
            for node in _ast.walk(tree):
                if isinstance(node, _ast.While):
                    vname = _loop_neg_one_var(node.test)
                    if not vname:
                        continue
                    for st in _iter_loop_tries(node.body):
                        has_exiting_eof = any(
                            h.type is not None
                            and "EOF" in _ast.unparse(h.type)
                            and _handler_exits_loop(h)
                            for h in st.handlers
                        )
                        resets_broad = any(
                            (h.type is None or _ast.unparse(h.type) in ("Exception", "BaseException"))
                            and _handler_resets_var(h, vname)
                            for h in st.handlers
                        )
                        if resets_broad and not has_exiting_eof:
                            return False, f"{cfg_p} still contains unbounded bare-except pexpect.EOF spin loop"

    try:
        import yaml as _yaml
        for yml_p in glob.glob("/opt/unetlab/html/templates/*/*.yml"):
            with open(yml_p, "r", encoding="utf-8", errors="ignore") as yf:
                ydata = _yaml.safe_load(yf.read())
            if isinstance(ydata, dict) and isinstance(ydata.get("qemu_options"), str):
                qo = ydata["qemu_options"]
                if re.search(r"-(display|serial)\s+-(device|vga)\b", qo) or '-vga none -nographic -device virtio-balloon-pci XRv' in qo:
                    return False, f"Corrupted qemu_options in template {yml_p}"
    except ImportError:
        pass

    return True, "IOSv normalizer, EOF-safe config_scripts, valid templates & selfheal verified"


def test_opt18_cluster_ui_and_sat_orphan_cleanup():
    """Test 18b: Verify 8.4.x clusters island and satellite orphan cleanup."""
    role = _get_host_role()

    islands = glob.glob("/opt/unetlab/html/themes/*/islands/js/clusters.*.js")
    if not islands:
        return False, "8.4.x clusters.*.js Svelte island missing"

    orphan_py = "/usr/local/bin/pnet-sat-orphan-cleanup.py"
    if not os.path.isfile(orphan_py) or not os.access(orphan_py, os.X_OK):
        return False, f"{orphan_py} missing or not executable"
    ok_oc, err_oc = run_cmd([sys.executable, "-m", "py_compile", orphan_py])
    if not ok_oc:
        return False, f"py_compile failed for {orphan_py}: {err_oc}"

    ok_t, out_t = run_cmd(["systemctl", "is-active", "pnet-sat-orphan-cleanup.timer"])
    if not ok_t or out_t != "active":
        return False, f"pnet-sat-orphan-cleanup.timer is {out_t} on {role} (expected active)"
    dry_args = [sys.executable, orphan_py, "--dry-run"] if role == "satellite" else [sys.executable, orphan_py, "--master-safe", "--dry-run"]
    ok_dry, out_dry = run_cmd(dry_args)
    if not ok_dry:
        return False, f"{' '.join(dry_args)} failed: {out_dry}"

    return True, f"Role={role}: 8.4.x clusters island and orphan cleanup ({'--master-safe' if role != 'satellite' else 'satellite'}) verified"


def test_opt19_ise_virtio_and_template():
    """Test 18: Verify Cisco ISE VirtIO initramfs guard and optimized templates (ise/fmc7/ftd7/winserver/viosl2)."""
    ise_fixer = "/usr/local/bin/pnet-fix-ise-virtio.py"
    if not os.path.isfile(ise_fixer) or not os.access(ise_fixer, os.X_OK):
        return False, f"{ise_fixer} missing or not executable"
    ok_c, out_c = run_cmd([sys.executable, "-m", "py_compile", ise_fixer])
    if not ok_c:
        return False, f"py_compile failed for {ise_fixer}: {out_c}"
    fixer_src = open(ise_fixer, "r", encoding="utf-8", errors="ignore").read()
    for token in ("APPSRV_MARKER", "IGNITE_MARKER", "pnet-ise-guard"):
        if token not in fixer_src:
            return False, f"{ise_fixer} missing ISE IP-guard injection logic ({token})"
    ok_chk, out_chk = run_cmd([sys.executable, ise_fixer, "--check", "--quiet"], timeout=60)
    if not ok_chk:
        return False, f"pnet-fix-ise-virtio.py --check reported drift: {out_chk}"

    compact_py = "/usr/local/bin/pnet-compact-overlays.py"
    if not os.path.isfile(compact_py) or not os.access(compact_py, os.X_OK):
        return False, f"{compact_py} missing or not executable"
    ok_cc, out_cc = run_cmd([sys.executable, "-m", "py_compile", compact_py])
    if not ok_cc:
        return False, f"py_compile failed for {compact_py}: {out_cc}"
    ok_cd, out_cd = run_cmd([sys.executable, compact_py, "--dry-run"], timeout=30)
    if not ok_cd:
        return False, f"{compact_py} --dry-run failed: {out_cd}"
    ok_ct, out_ct = run_cmd(["systemctl", "is-active", "pnet-compact-overlays.timer"])
    if not ok_ct or out_ct != "active":
        return False, f"pnet-compact-overlays.timer is {out_ct}, expected active"

    try:
        import yaml as _yaml
    except ImportError:
        _yaml = None

    headless_specs = [
        ("ise.yml", 16384, None),
        ("fmc7.yml", 8192, 2),
        ("ftd7.yml", 8192, 4),
    ]
    for tmpl_name, min_ram, max_cpu in headless_specs:
        for arch_dir in ("intel", "amd"):
            yml_p = f"/opt/unetlab/html/templates/{arch_dir}/{tmpl_name}"
            if not os.path.isfile(yml_p):
                continue
            raw = open(yml_p, "r", encoding="utf-8", errors="ignore").read()
            if _yaml is not None:
                data = _yaml.safe_load(raw) or {}
                if str(data.get("console", "")).lower() != "telnet":
                    return False, f"{yml_p} console is {data.get('console')}, expected telnet"
                if int(data.get("ram") or 0) < min_ram or (tmpl_name in ("fmc7.yml", "ftd7.yml") and int(data.get("ram") or 0) > min_ram):
                    return False, f"{yml_p} ram is {data.get('ram')}, expected {min_ram}"
                if max_cpu is not None and int(data.get("cpu") or 0) != max_cpu:
                    return False, f"{yml_p} cpu is {data.get('cpu')}, expected {max_cpu}"
                if data.get("qemu_nic") != "virtio-net-pci":
                    return False, f"{yml_p} qemu_nic is {data.get('qemu_nic')}, expected virtio-net-pci"
                if "qemu_version" in data and str(data.get("qemu_version")) in ("2.12.0", "4.1.0", "5.2.0"):
                    return False, f"{yml_p} retains stale qemu_version {data.get('qemu_version')}"
                qo = str(data.get("qemu_options") or "")
                if "-cpu host,+invtsc,migratable=no" not in qo or "-vga none" not in qo or "-nographic" not in qo:
                    return False, f"{yml_p} qemu_options missing required headless flags: {qo}"
                if "-serial mon:stdio" in qo or "-serial none" in qo or "-display none" in qo or "-vga std" in qo:
                    return False, f"{yml_p} qemu_options retains conflicting VNC/stdio flags: {qo}"

    for arch_dir in ("intel", "amd"):
        yml_p = f"/opt/unetlab/html/templates/{arch_dir}/winserver.yml"
        if not os.path.isfile(yml_p):
            continue
        raw = open(yml_p, "r", encoding="utf-8", errors="ignore").read()
        if _yaml is not None:
            data = _yaml.safe_load(raw) or {}
            if str(data.get("console", "")).lower() != "vnc":
                return False, f"{yml_p} console is {data.get('console')}, expected vnc"
            if int(data.get("ram") or 0) != 4096:
                return False, f"{yml_p} ram is {data.get('ram')}, expected 4096"
            if "qemu_version" in data and str(data.get("qemu_version")) == "4.1.0":
                return False, f"{yml_p} retains stale qemu_version 4.1.0"
            qo = str(data.get("qemu_options") or "")
            if "-usbdevice tablet" not in qo or "-vga " not in qo:
                return False, f"{yml_p} missing graphical VNC/tablet options: {qo}"

    for arch_dir in ("intel", "amd"):
        yml_p = f"/opt/unetlab/html/templates/{arch_dir}/viosl2.yml"
        if not os.path.isfile(yml_p):
            continue
        raw = open(yml_p, "r", encoding="utf-8", errors="ignore").read()
        if _yaml is not None:
            data = _yaml.safe_load(raw) or {}
            if str(data.get("eth_format") or "") != "Gi{0}/{0-3}":
                return False, f"{yml_p} eth_format is {data.get('eth_format')!r}, expected 'Gi{{0}}/{{0-3}}'"
            if int(data.get("ram") or 0) != 512:
                return False, f"{yml_p} ram is {data.get('ram')}, expected 512"

    return True, "Cisco ISE VirtIO initramfs guard & optimized ise/fmc7/ftd7/winserver/viosl2 templates verified"


def test_opt20_sdwan_optimization():
    """Test 19: Verify SD-WAN templates, wrapper runtime safeguards, and config_vtedge/c8000vcm/csr1000v scripts."""
    wrapper = "/usr/local/bin/pnet-qemu-wrapper"
    if not os.path.isfile(wrapper) or not os.access(wrapper, os.X_OK):
        return False, "pnet-qemu-wrapper not found or not executable"

    stage = "/usr/local/lib/pnet-azam-patches"
    cfg_pairs = [
        (f"{stage}/overlays/config_vtedge.py", "/opt/unetlab/config_scripts/config_vtedge.py"),
        (f"{stage}/overlays/config_c8000vcm.py", "/opt/unetlab/config_scripts/config_c8000vcm.py"),
        (f"{stage}/overlays/config_csr1000v.py", "/opt/unetlab/config_scripts/config_csr1000v.py"),
    ]
    for src_p, dst_p in cfg_pairs:
        if not os.path.isfile(dst_p):
            return False, f"Missing SD-WAN config script: {dst_p}"
        ok_c, out_c = run_cmd([sys.executable, "-m", "py_compile", dst_p])
        if not ok_c:
            return False, f"py_compile failed for {dst_p}: {out_c}"
        with open(dst_p, "r", encoding="utf-8", errors="ignore") as f:
            csrc = f.read()
        if "except pexpect.EOF:" not in csrc:
            return False, f"{dst_p} missing pexpect.EOF loop guard"
        if os.path.basename(dst_p) == "config_vtedge.py" and ("secret =" not in csrc or "re.sub('.*#'" in csrc):
            return False, f"{dst_p} missing secret definition or retains greedy .*# truncation bug"
        if os.path.isfile(src_p) and open(src_p, "rb").read() != open(dst_p, "rb").read():
            return False, f"{dst_p} out of sync with {src_p}"

    try:
        import yaml as _yaml
    except ImportError:
        _yaml = None

    sdwan_specs = [
        ("catmanager.yml", 24576, 4, "virtio-net-pci", True),
        ("catcontrol.yml", 1024, 1, "virtio-net-pci", True),
        ("catvalid.yml", 1024, 1, "virtio-net-pci", True),
        ("catvedge.yml", 2048, 2, "virtio-net-pci", True),
        ("vtedge.yml", 1024, 1, "virtio-net-pci", True),
        ("catc8k.yml", 4096, 2, "virtio-net-pci", True),
        ("catc1k.yml", 4096, 2, "virtio-net-pci", True),
        ("c8000v.yml", 4096, 2, "virtio-net-pci", True),
        ("c8000vcm.yml", 4096, 2, "virtio-net-pci", True),
        ("veloorch.yml", 8192, 2, "virtio-net-pci", True),
        ("velogw.yml", 4096, 2, "virtio-net-pci", True),
        ("128T.yml", 4096, 2, "virtio-net-pci", True),
    ]
    for tmpl_name, exp_ram, exp_cpu, exp_nic, headless in sdwan_specs:
        for arch_dir in ("intel", "amd"):
            yml_p = f"/opt/unetlab/html/templates/{arch_dir}/{tmpl_name}"
            if not os.path.isfile(yml_p):
                continue
            raw = open(yml_p, "r", encoding="utf-8", errors="ignore").read()
            if _yaml is not None:
                data = _yaml.safe_load(raw) or {}
                if int(data.get("ram") or 0) != exp_ram:
                    return False, f"{yml_p} ram is {data.get('ram')}, expected {exp_ram}"
                if int(data.get("cpu") or 0) != exp_cpu:
                    return False, f"{yml_p} cpu is {data.get('cpu')}, expected {exp_cpu}"
                if tmpl_name == "catmanager.yml" and int(data.get("cpulimit") or 0) != 0:
                    return False, f"{yml_p} cpulimit is {data.get('cpulimit')}, expected 0"
                if data.get("qemu_nic") != exp_nic:
                    return False, f"{yml_p} qemu_nic is {data.get('qemu_nic')}, expected {exp_nic}"
                if "qemu_version" in data and str(data.get("qemu_version")) in ("2.12.0", "3.1.0", "4.1.0", "5.2.0"):
                    return False, f"{yml_p} retains stale qemu_version {data.get('qemu_version')}"
                qo = str(data.get("qemu_options") or "")
                if "-cpu host,+invtsc,migratable=no" not in qo:
                    return False, f"{yml_p} qemu_options missing -cpu host,+invtsc,migratable=no: {qo}"
                if qo.count("-cpu") > 1:
                    return False, f"{yml_p} retains duplicate -cpu flags: {qo}"
                if headless and ("-vga none" not in qo or "-nographic" not in qo or "-vga std" in qo or "-usbdevice tablet" in qo):
                    return False, f"{yml_p} missing headless -vga none -nographic cleanup: {qo}"

    with tempfile.TemporaryDirectory() as tmpdir:
        wcopy = os.path.join(tmpdir, "qemu-system-x86_64")
        rcopy = os.path.join(tmpdir, "qemu-system-x86_64.real")
        shutil.copy2(wrapper, wcopy)
        os.chmod(wcopy, 0o755)
        with open(rcopy, "w", encoding="utf-8") as rf:
            rf.write("#!/bin/sh\nif [ \"$1\" = \"--version\" ]; then echo 'QEMU emulator version 10.2.1'; exit 0; fi\nprintf '%s\\n' \"$@\"\n")
        os.chmod(rcopy, 0o755)

        catm_dir = os.path.join(tmpdir, "catmanager_node")
        os.makedirs(catm_dir, exist_ok=True)
        res_catm = subprocess.run(
            [wcopy, "-nographic", "-m", "32384",
             "-hda", "/opt/unetlab/addons/qemu/catmanager-20.12/virtioa.qcow2",
             "-device", "virtio-net-pci,netdev=net0", "-netdev", "tap,id=net0,ifname=vunl5_0,script=no"],
            cwd=catm_dir, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, check=True, timeout=15
        )
        catm_args = res_catm.stdout.splitlines()
        if "-m" not in catm_args or catm_args[catm_args.index("-m") + 1] != "24576":
            return False, f"Wrapper failed to clamp catmanager 32384->24576 MB: {catm_args}"
        if os.path.exists("/dev/kvm") and "host,+invtsc,migratable=no" not in catm_args:
            return False, f"Wrapper failed to inject -cpu host,+invtsc,migratable=no on catmanager: {catm_args}"
        if not any("virtio-balloon-pci" in a and "free-page-reporting=on" in a for a in catm_args):
            return False, f"Wrapper missed free-page-reporting=on on catmanager balloon: {catm_args}"

        res_catm16 = subprocess.run(
            [wcopy, "-nographic", "-m", "16384",
             "-hda", "/opt/unetlab/addons/qemu/catmanager-20.18.2.1/virtioa.qcow2",
             "-device", "virtio-net-pci,netdev=net0", "-netdev", "tap,id=net0,ifname=vunl5_0,script=no"],
            cwd=catm_dir, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, check=True, timeout=15
        )
        catm16_args = res_catm16.stdout.splitlines()
        if "-m" not in catm16_args or catm16_args[catm16_args.index("-m") + 1] != "24576":
            return False, f"Wrapper failed to normalize catmanager 16384->24576 MB: {catm16_args}"

        c8k_dir = os.path.join(tmpdir, "catc8k_node")
        os.makedirs(c8k_dir, exist_ok=True)
        res_c8k = subprocess.run(
            [wcopy, "-nographic", "-m", "3096",
             "-hda", "/opt/unetlab/addons/qemu/catc8k-17.18.02/virtioa.qcow2",
             "-device", "vmxnet3,netdev=net0", "-netdev", "tap,id=net0,ifname=vunl6_0,script=no"],
            cwd=c8k_dir, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, check=True, timeout=15
        )
        c8k_args = res_c8k.stdout.splitlines()
        if "-m" not in c8k_args or c8k_args[c8k_args.index("-m") + 1] != "4096":
            return False, f"Wrapper failed to enforce 4096 MB RAM floor on catc8k: {c8k_args}"
        if "virtio-net-pci,netdev=net0,csum=off,gso=off" not in c8k_args:
            return False, f"Wrapper failed to upgrade catc8k vmxnet3 -> virtio-net-pci,csum=off,gso=off: {c8k_args}"
        if os.path.exists("/dev/vhost-net") and not any("vhost=on" in a for a in c8k_args):
            return False, f"Wrapper missed vhost=on on catc8k virtio-net-pci TAP: {c8k_args}"

    return True, "SD-WAN templates, wrapper safeguards (catmanager/c8000v/vtedge/128T/VeloCloud/Versa), and config scripts verified"


def test_opt21_wlc_and_ap_optimization():
    """Test 20: Verify WLC/AP/WiFi templates, wrapper clamping/FPR/CPU, non-blocking lab lock & debounce."""
    wrapper = "/usr/local/bin/pnet-qemu-wrapper"
    if not os.path.isfile(wrapper) or not os.access(wrapper, os.X_OK):
        return False, "pnet-qemu-wrapper not found or not executable"

    try:
        import yaml as _yaml
    except ImportError:
        _yaml = None

    # (tmpl, ram, cpu, cpulimit_or_None, nic, console, forbid_substrings)
    wlc_specs = [
        ("c9800cl.yml", 4096, 2, 0, "virtio-net-pci", "telnet", ("-vga std", "-usbdevice tablet")),
        ("vwlc.yml", 2048, 1, None, None, "telnet", ("-vga std", "-usbdevice tablet")),
        ("cvap.yml", 1536, 1, None, "virtio-net-pci", "telnet", ("-vga std",)),
        ("cvapvw.yml", 1536, 1, None, "e1000", "telnet", ("-serial mon:stdio",)),
        ("cwificlient.yml", 2048, 1, None, "virtio-net-pci", "vnc", ("-vga none", "-nographic")),
        ("wificlient.yml", 2048, 1, None, "virtio-net-pci", "vnc", ("-vga none", "-nographic")),
        ("wifiap.yml", None, 1, None, "virtio-net-pci", "telnet", ()),
        ("wifista.yml", None, 1, None, "virtio-net-pci", "telnet", ()),
    ]
    for tmpl_name, exp_ram, exp_cpu, exp_limit, exp_nic, exp_con, forbid_subs in wlc_specs:
        for arch_dir in ("intel", "amd"):
            yml_p = f"/opt/unetlab/html/templates/{arch_dir}/{tmpl_name}"
            if not os.path.isfile(yml_p):
                continue
            raw = open(yml_p, "r", encoding="utf-8", errors="ignore").read()
            if _yaml is not None:
                data = _yaml.safe_load(raw) or {}
                if exp_ram is not None and int(data.get("ram") or 0) != exp_ram:
                    return False, f"{yml_p} ram is {data.get('ram')}, expected {exp_ram}"
                if int(data.get("cpu") or 0) != exp_cpu:
                    return False, f"{yml_p} cpu is {data.get('cpu')}, expected {exp_cpu}"
                if exp_limit is not None and int(data.get("cpulimit") or 0) != exp_limit:
                    return False, f"{yml_p} cpulimit is {data.get('cpulimit')}, expected {exp_limit}"
                if exp_nic is not None and data.get("qemu_nic") != exp_nic:
                    return False, f"{yml_p} qemu_nic is {data.get('qemu_nic')}, expected {exp_nic}"
                if str(data.get("console") or "").lower() != exp_con:
                    return False, f"{yml_p} console is {data.get('console')}, expected {exp_con}"
                if "qemu_version" in data and str(data.get("qemu_version")) in ("2.4.0", "2.12.0", "3.1.0", "4.1.0", "5.2.0"):
                    return False, f"{yml_p} retains stale qemu_version {data.get('qemu_version')}"
                qo = str(data.get("qemu_options") or "")
                if "-cpu host,+invtsc,migratable=no" not in qo:
                    return False, f"{yml_p} missing -cpu host,+invtsc,migratable=no: {qo}"
                for bad in forbid_subs:
                    if bad in qo:
                        return False, f"{yml_p} contains forbidden flag {bad!r}: {qo}"

    # Validate runtime wrapper behaviors for c9800cl, cvap, cvapvw, and cwificlient
    with tempfile.TemporaryDirectory() as tmpdir:
        wcopy = os.path.join(tmpdir, "qemu-system-x86_64")
        rcopy = os.path.join(tmpdir, "qemu-system-x86_64.real")
        shutil.copy2(wrapper, wcopy)
        os.chmod(wcopy, 0o755)
        with open(rcopy, "w", encoding="utf-8") as rf:
            rf.write("#!/bin/sh\nif [ \"$1\" = \"--version\" ]; then echo 'QEMU emulator version 10.2.1'; exit 0; fi\nprintf '%s\\n' \"$@\"\n")
        os.chmod(rcopy, 0o755)

        wlc_dir = os.path.join(tmpdir, "c9800cl_node")
        os.makedirs(wlc_dir, exist_ok=True)
        res_wlc = subprocess.run(
            [wcopy, "-nographic", "-m", "8192",
             "-hda", "/opt/unetlab/addons/qemu/c9800cl-17.18.03/virtioa.qcow2",
             "-device", "vmxnet3,netdev=net0", "-netdev", "tap,id=net0,ifname=vunl7_0,script=no"],
            cwd=wlc_dir, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, check=True, timeout=15
        )
        wlc_args = res_wlc.stdout.splitlines()
        if "-m" not in wlc_args or wlc_args[wlc_args.index("-m") + 1] != "4096":
            return False, f"Wrapper failed to clamp c9800cl 8192->4096 MB: {wlc_args}"
        if "virtio-net-pci,netdev=net0,csum=off,gso=off" not in wlc_args:
            return False, f"Wrapper failed to upgrade c9800cl vmxnet3->virtio-net-pci,csum=off,gso=off: {wlc_args}"
        if not any("virtio-balloon-pci" in a and "free-page-reporting=on" in a for a in wlc_args):
            return False, f"Wrapper missed free-page-reporting=on on c9800cl: {wlc_args}"

        env_keep = os.environ.copy()
        env_keep["PNET_KEEP_WLC_RAM"] = "1"
        res_keep = subprocess.run(
            [wcopy, "-nographic", "-m", "8192",
             "-hda", "/opt/unetlab/addons/qemu/c9800cl-17.18.03/virtioa.qcow2",
             "-device", "virtio-net-pci,netdev=net0", "-netdev", "tap,id=net0,ifname=vunl7_0,script=no"],
            cwd=wlc_dir, env=env_keep, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, check=True, timeout=15
        )
        keep_args = res_keep.stdout.splitlines()
        if "-m" not in keep_args or keep_args[keep_args.index("-m") + 1] != "8192":
            return False, f"PNET_KEEP_WLC_RAM=1 failed to preserve 8192 MB: {keep_args}"

        apvw_dir = os.path.join(tmpdir, "cvapvw_node")
        os.makedirs(apvw_dir, exist_ok=True)
        res_apvw = subprocess.run(
            [wcopy, "-nographic", "-m", "2048",
             "-hda", "/opt/unetlab/addons/qemu/cvapvw-6.0-flexdynamic/sataa.qcow2",
             "-device", "e1000,netdev=net0", "-netdev", "tap,id=net0,ifname=vunl7_1,script=no"],
            cwd=apvw_dir, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, check=True, timeout=15
        )
        apvw_args = res_apvw.stdout.splitlines()
        if "-m" not in apvw_args or apvw_args[apvw_args.index("-m") + 1] != "1536":
            return False, f"Wrapper failed to clamp cvapvw 2048->1536 MB: {apvw_args}"
        if "e1000,netdev=net0" not in apvw_args or any("virtio-net-pci" in a for a in apvw_args):
            return False, f"Wrapper must preserve e1000 on cvapvw (no virtio_net in initrd): {apvw_args}"
        if not any("virtio-balloon-pci" in a and "free-page-reporting=on" in a for a in apvw_args):
            return False, f"Wrapper missed free-page-reporting=on on cvapvw: {apvw_args}"

        cli_dir = os.path.join(tmpdir, "cwificlient_node")
        os.makedirs(cli_dir, exist_ok=True)
        res_cli = subprocess.run(
            [wcopy, "-m", "3072", "-vga", "virtio",
             "-hda", "/opt/unetlab/addons/qemu/cwificlient-ubuntu24-26.2-gui/virtioa.qcow2",
             "-device", "virtio-net-pci,netdev=net0", "-netdev", "tap,id=net0,ifname=vunl7_2,script=no"],
            cwd=cli_dir, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, check=True, timeout=15
        )
        cli_args = res_cli.stdout.splitlines()
        if "-m" not in cli_args or cli_args[cli_args.index("-m") + 1] != "2048":
            return False, f"Wrapper failed to clamp cwificlient 3072->2048 MB: {cli_args}"
        if os.path.exists("/dev/kvm") and "host,+invtsc,migratable=no" not in cli_args:
            return False, f"Wrapper failed to inject -cpu host,+invtsc,migratable=no on cwificlient: {cli_args}"

    # Verify non-blocking sanitizer lock skips busy .unl cleanly + debounced path unit + selfheal/ksm coverage
    import importlib.util, fcntl as _fcntl
    san_p = "/usr/local/bin/pnet-sanitize-labs.py"
    spec_s = importlib.util.spec_from_file_location("pnet_san_test", san_p)
    san_mod = importlib.util.module_from_spec(spec_s)
    spec_s.loader.exec_module(san_mod)
    if getattr(san_mod, "SANITIZER_VERSION", 0) < 8:
        return False, f"pnet-sanitize-labs.py SANITIZER_VERSION is {getattr(san_mod, 'SANITIZER_VERSION', 0)}, expected >= 8"

    with tempfile.TemporaryDirectory() as sdir:
        unl_p = os.path.join(sdir, "wlc_test.unl")
        with open(unl_p, "w", encoding="utf-8") as uf:
            uf.write(
                '<lab name="t"><topology><nodes>'
                '<node id="1" type="qemu" template="c9800cl" name="WLC1" cpu="4" ram="8192" cpulimit="1" qemu_nic="vmxnet3" console="telnet" qemu_options="-nographic"/>'
                '<node id="2" type="qemu" template="cvap" name="AP1" cpu="1" ram="2048" cpulimit="1" qemu_nic="e1000" console="telnet" qemu_options="-nographic"/>'
                '<node id="3" type="qemu" template="cwificlient" name="PC1" cpu="2" ram="3072" cpulimit="1" qemu_nic="virtio-net-pci" console="vnc" qemu_options="-vga virtio"/>'
                '</nodes></topology></lab>'
            )
        # Hold .lock.flock from another fd -> sanitizer must defer promptly (< 1.5s) instead of blocking forever
        holder = open(f"{unl_p}.lock.flock", "a+")
        _fcntl.flock(holder.fileno(), _fcntl.LOCK_EX)
        t0 = time.time()
        try:
            san_mod.sanitize_unl_file(unl_p, backup_root=None)
            holder.close()
            return False, "sanitize_unl_file did not defer when .lock.flock was held"
        except san_mod._LabBusyError:
            elapsed = time.time() - t0
            holder.close()
            if elapsed > 1.5:
                return False, f"Non-blocking flock waited too long ({elapsed:.2f}s)"

        if not san_mod.sanitize_unl_file(unl_p, backup_root=None):
            return False, "sanitize_unl_file failed to rewrite unheld WLC/AP/WiFi test lab"
        raw_out = open(unl_p, "r", encoding="utf-8").read()
        for tok in ('ram="4096"', 'cpu="2"', 'cpulimit="0"', 'ram="1536"', 'ram="2048"', 'cpu="1"', 'qemu_nic="virtio-net-pci"'):
            if tok not in raw_out:
                return False, f"Sanitized WLC/AP lab missing {tok}: {raw_out}"

    path_unit = "/etc/systemd/system/pnet-lab-sanitizer.path"
    svc_unit = "/etc/systemd/system/pnet-lab-sanitizer.service"
    if not os.path.isfile(path_unit) or not os.path.isfile(svc_unit):
        return False, f"Missing {path_unit} or {svc_unit}"
    pu_raw = open(path_unit, "r", encoding="utf-8", errors="ignore").read()
    su_raw = open(svc_unit, "r", encoding="utf-8", errors="ignore").read()
    if "TriggerLimitIntervalSec=0" not in pu_raw or "sleep 15" not in su_raw:
        return False, "Sanitizer debounce units missing TriggerLimitIntervalSec=0 / sleep 15"

    ksm_raw = open("/usr/local/sbin/pnet-ksm-burst.py", "r", encoding="utf-8", errors="ignore").read()
    if '"c9800cl"' not in ksm_raw or '"cvap"' not in ksm_raw or '"cwificlient"' not in ksm_raw:
        return False, "/usr/local/sbin/pnet-ksm-burst.py missing WLC/AP/WiFi tokens"

    sh_raw = open("/usr/local/sbin/pnet-azam-selfheal", "r", encoding="utf-8", errors="ignore").read()
    if "WLC_WIFI_YML_SHA" not in sh_raw or "CC9KV_SHA" not in sh_raw:
        return False, "/usr/local/sbin/pnet-azam-selfheal missing WLC_WIFI_YML_SHA or CC9KV_SHA tracking"

    # Verify hardened config_cat9kv.py handles IOS-XE `Enter your selection:` Day-0 dialog & pushes C9800-CL config
    c9k_src = "/usr/local/lib/pnet-azam-patches/overlays/config_cat9kv.py"
    c9k_dst = "/opt/unetlab/config_scripts/config_cat9kv.py"
    if not os.path.isfile(c9k_dst):
        return False, f"Missing {c9k_dst}"
    ok_c9k, err_c9k = run_cmd([sys.executable, "-m", "py_compile", c9k_dst])
    if not ok_c9k:
        return False, f"py_compile failed for {c9k_dst}: {err_c9k}"
    if os.path.isfile(c9k_src) and open(c9k_src, "rb").read() != open(c9k_dst, "rb").read():
        return False, f"{c9k_dst} out of sync with {c9k_src}"

    import socket as _socket, threading as _threading
    received_lines = []
    srv = _socket.socket(_socket.AF_INET, _socket.SOCK_STREAM)
    srv.bind(("127.0.0.1", 0))
    srv.listen(1)
    srv.settimeout(15)
    mock_port = srv.getsockname()[1]

    def _mock_c9800_console():
        try:
            conn, _ = srv.accept()
        except OSError:
            return
        conn.settimeout(15)
        try:
            conn.sendall(b"\r\nWould you like to enter the initial configuration dialog? [yes/no]: ")
            buf = b""
            stage = 0
            host = b"WLC"
            in_conf = False
            while stage < 10:
                try:
                    chunk = conn.recv(4096)
                except OSError:
                    break
                if not chunk:
                    break
                # Strip any telnet IAC sequences before parsing lines
                cleaned_b = bytes(b for b in chunk if b < 240)
                buf += cleaned_b.replace(b"\r\n", b"\n").replace(b"\r", b"\n")
                while b"\n" in buf:
                    ln, buf = buf.split(b"\n", 1)
                    s = ln.decode("utf-8", errors="ignore").strip()
                    if s:
                        received_lines.append(s)
                    if stage == 0 and s == "no":
                        stage = 1
                        conn.sendall(b"\r\nEnter enable secret: ")
                    elif stage == 1 and s == "Pnetlab123":
                        stage = 2
                        conn.sendall(b"\r\nConfirm enable secret: ")
                    elif stage == 2 and s == "Pnetlab123":
                        stage = 3
                        conn.sendall(b"\r\n[0] Go to the IOS command prompt without saving this config.\r\nEnter your selection: ")
                    elif stage == 3 and s == "0":
                        stage = 4
                        conn.sendall(b"\r\nPress RETURN to get started!\r\n")
                    elif stage == 4 and s == "":
                        stage = 5
                        conn.sendall(b"\r\n" + host + b">")
                    elif stage == 5 and s == "":
                        conn.sendall(b"\r\n" + host + b">")
                    elif stage == 5 and s == "enable":
                        stage = 6
                        conn.sendall(b"Password: ")
                    elif stage == 6:
                        if s == "Pnetlab123":
                            stage = 7
                            conn.sendall(b"\r\n" + host + b"#")
                        else:
                            conn.sendall(b"\r\nPassword: ")
                    elif stage == 7:
                        if s == "configure terminal":
                            in_conf = True
                            conn.sendall(b"\r\n" + host + b"(config)#")
                        elif in_conf:
                            if s.startswith("hostname "):
                                host = s.split()[1].encode("ascii", errors="ignore")
                            if s == "end":
                                in_conf = False
                                conn.sendall(b"\r\n" + host + b"#")
                            else:
                                conn.sendall(b"\r\n" + host + b"(config)#")
                        elif s.startswith("write mem"):
                            conn.sendall(b"\r\nBuilding configuration...\r\n[OK]\r\n" + host + b"#")
                        elif s.startswith("show startup-config"):
                            conn.sendall(b"\r\nhostname " + host + b"\r\n" + host + b"#")
                        elif s == "quit":
                            stage = 10
                            break
                        else:
                            conn.sendall(b"\r\n" + host + b"#")
        finally:
            try:
                conn.close()
            except OSError:
                pass

    t = _threading.Thread(target=_mock_c9800_console, daemon=True)
    t.start()
    try:
        with tempfile.TemporaryDirectory() as cdir:
            sc_p = os.path.join(cdir, "startup-config")
            lk_p = os.path.join(cdir, ".lock")
            open(lk_p, "w").close()
            with open(sc_p, "w", encoding="utf-8") as sf:
                sf.write("hostname C9800-CL-Anchor\ninterface GigabitEthernet1\n no switchport\n ip address 192.168.1.214 255.255.255.0\n no shutdown\n")
            res_c9k = subprocess.run(
                [sys.executable, c9k_dst, "-a", "put", "-p", str(mock_port), "-t", "25", "-f", sc_p],
                stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, timeout=25, check=False
            )
            if res_c9k.returncode != 0:
                return False, f"config_cat9kv.py Day-0 put failed (rc={res_c9k.returncode}): {res_c9k.stdout} {res_c9k.stderr} lines={received_lines}"
            if os.path.exists(lk_p) or not os.path.exists(os.path.join(cdir, ".configured")):
                return False, "config_cat9kv.py failed to clear .lock / create .configured"
            if "0" not in received_lines or "no switchport" not in received_lines or "ip address 192.168.1.214 255.255.255.0" not in received_lines:
                return False, f"config_cat9kv.py did not push expected selection/interface lines: {received_lines}"
    finally:
        srv.close()

    return True, "WLC/AP/WiFi templates, wrapper clamping/FPR/CPU, non-blocking flock, debounce & config_cat9kv verified"


def test_opt22_cidata_and_cluster_placement_fixes():
    """Test 21: Verify Bugs 14 & 15 fixes (cVAP empty config.iso heal, cluster_host XML sync, overlay parity)."""
    # 1. Verify pnet-qemu-wrapper repacks empty config.iso + adds WLC_DHCP_OPT43=1 cleanly
    wrapper = "/usr/local/bin/pnet-qemu-wrapper"
    if not shutil.which("genisoimage") and not shutil.which("mkisofs"):
        return False, "Neither genisoimage nor mkisofs available for cidata test"
    with tempfile.TemporaryDirectory() as tmpdir:
        wcopy = os.path.join(tmpdir, "qemu-system-x86_64")
        rcopy = os.path.join(tmpdir, "qemu-system-x86_64.real")
        shutil.copy2(wrapper, wcopy)
        os.chmod(wcopy, 0o755)
        with open(rcopy, "w", encoding="utf-8") as rf:
            rf.write("#!/bin/sh\nif [ \"$1\" = \"--version\" ]; then echo 'QEMU emulator version 10.2.1'; exit 0; fi\nprintf '%s\\n' \"$@\"\n")
        os.chmod(rcopy, 0o755)

        cvap_dir = os.path.join(tmpdir, "cvap_node")
        empty_src = os.path.join(tmpdir, "empty_src")
        os.makedirs(cvap_dir, exist_ok=True)
        os.makedirs(empty_src, exist_ok=True)
        with open(os.path.join(cvap_dir, "apvirtual.env"), "w", encoding="utf-8") as ef:
            ef.write("AP_TYPE=9178\nWLC_IP=192.168.1.208\nCAPWAP_VER=17.18.3.18\n")
        iso_tool = shutil.which("genisoimage") or shutil.which("mkisofs")
        iso_out = os.path.join(cvap_dir, "config.iso")
        subprocess.run([iso_tool, "-quiet", "-volid", "cidata", "-joliet", "-rock", "-o", iso_out, empty_src], check=True)
        subprocess.run(
            [wcopy, "-nographic", "-drive", "file=sataa.qcow2,if=none,id=d0", "-drive", "file=config.iso,if=ide,media=cdrom,index=3"],
            cwd=cvap_dir, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, check=True, timeout=15
        )
        if shutil.which("isoinfo"):
            ok_iso, out_iso = run_cmd(["isoinfo", "-R", "-l", "-i", iso_out])
            if not ok_iso or "apvirtual.env" not in out_iso.lower():
                return False, f"pnet-qemu-wrapper failed to repack apvirtual.env into config.iso: {out_iso}"
        with open(os.path.join(cvap_dir, "apvirtual.env"), "r", encoding="utf-8") as ef2:
            if "WLC_DHCP_OPT43=1" not in ef2.read():
                return False, "pnet-qemu-wrapper failed to inject WLC_DHCP_OPT43=1 into apvirtual.env"

    # 3. Verify sanitize-labs DB<->XML cluster_host reconciliation
    san_path = "/usr/local/bin/pnet-sanitize-labs.py"
    spec = importlib.util.spec_from_file_location("pnet_san_bug15", san_path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    if getattr(mod, "SANITIZER_VERSION", 0) < 9 or not hasattr(mod, "_get_db_placements"):
        return False, "sanitize-labs.py missing Bug 15 cluster_host reconciler (v9+)"
    with tempfile.TemporaryDirectory() as dbdir:
        import sqlite3
        dbp = os.path.join(dbdir, "pnetlab.db")
        conn = sqlite3.connect(dbp)
        conn.execute("CREATE TABLE cluster_placements (placement_lab TEXT, placement_nid INTEGER, placement_host INTEGER)")
        conn.execute("INSERT INTO cluster_placements VALUES ('11111111-2222-3333-4444-555555555555', 13, 2)")
        conn.commit()
        conn.close()
        pl = mod._get_db_placements("11111111-2222-3333-4444-555555555555", db_path=dbp)
        if pl.get("13") != 2:
            return False, f"_get_db_placements failed to read DB placement: {pl}"

    # 4. Verify staged overlay parity
    stage_ov = "/usr/local/lib/pnet-azam-patches/overlays"
    for fn in ("config_cat9kv.py", "config_asav.py"):
        s1 = os.path.join(stage_ov, fn)
        s2 = os.path.join("/opt/unetlab/config_scripts", fn)
        if os.path.isfile(s1) and os.path.isfile(s2):
            if open(s1, "rb").read() != open(s2, "rb").read():
                return False, f"Drift detected between {s1} and {s2}"

    return True, "cVAP empty config.iso + OPT43 self-heal, cluster_host DB<->XML sync & overlay parity verified"


def test_opt23_windows_kvm_hv_optimization():
    """Test 22: Verify Windows Hyper-V enlightenments and template tuning (Bug 17)."""
    for arch in ("intel", "amd"):
        for tname in ("win.yml", "win10.yml", "win11.yml", "winserver.yml"):
            tp = f"/opt/unetlab/html/templates/{arch}/{tname}"
            if not os.path.isfile(tp):
                continue
            with open(tp, "r", encoding="utf-8", errors="ignore") as f:
                raw = f.read()
            if "hv_time" not in raw or "hv_relaxed" not in raw:
                return False, f"{tp} missing Hyper-V enlightenments (hv_time/hv_relaxed)"
            if tname in ("win.yml", "win10.yml"):
                m_ram = re.search(r"(?m)^ram:\s*(\d+)", raw)
                m_cpu = re.search(r"(?m)^cpu:\s*(\d+)", raw)
                if not m_ram or int(m_ram.group(1)) != 2048 or not m_cpu or int(m_cpu.group(1)) != 2:
                    return False, f"{tp} expected cpu: 2 and ram: 2048, got cpu={m_cpu.group(1) if m_cpu else '?'} ram={m_ram.group(1) if m_ram else '?'}"

    wrapper = "/usr/local/bin/pnet-qemu-wrapper"
    with tempfile.TemporaryDirectory() as tmpdir:
        wcopy = os.path.join(tmpdir, "qemu-system-x86_64")
        rcopy = os.path.join(tmpdir, "qemu-system-x86_64.real")
        shutil.copy2(wrapper, wcopy)
        os.chmod(wcopy, 0o755)
        with open(rcopy, "w", encoding="utf-8") as rf:
            rf.write("#!/bin/sh\nif [ \"$1\" = \"--version\" ]; then echo 'QEMU emulator version 10.2.1'; exit 0; fi\nprintf '%s\\n' \"$@\"\n")
        os.chmod(rcopy, 0o755)

        for label, cpu_in in (("win-10-corp-pc1-ise", "host,+fsgsbase"), ("win11-test", "max")):
            wdir = os.path.join(tmpdir, label)
            os.makedirs(wdir, exist_ok=True)
            with open(os.path.join(wdir, "virtioa.qcow2"), "wb") as qf:
                qf.write(b"QFI\xfb\x00\x00\x00\x03" + f"/opt/unetlab/addons/qemu/{label}/virtioa.qcow2".encode().ljust(256, b"\x00"))
            res = subprocess.run(
                [wcopy, "-vnc", ":10", "-vga", "std", "-device", "usb-tablet",
                 "-machine", "type=pc,accel=kvm", "-cpu", cpu_in, "-m", "2048",
                 "-drive", "file=virtioa.qcow2,if=virtio,cache=writeback"],
                cwd=wdir, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, check=True, timeout=15
            )
            args = res.stdout.splitlines()
            if "-cpu" not in args:
                return False, f"{label}: missing -cpu in wrapper output: {args}"
            cpu_out = args[args.index("-cpu") + 1]
            for req in ("hv_relaxed", "hv_spinlocks=0x1fff", "hv_vapic", "hv_time", "hv_vpindex", "hv_synic", "hv_stimer"):
                if req not in cpu_out:
                    return False, f"{label}: wrapper omitted {req} from -cpu ({cpu_out})"
            if "-vga" not in args or args[args.index("-vga") + 1] != "std":
                return False, f"{label}: wrapper altered graphical -vga std: {args}"

    # Also verify sanitize-labs preserves -vga std on Windows nodes omitting console=""
    san_path = "/usr/local/bin/pnet-sanitize-labs.py"
    spec = importlib.util.spec_from_file_location("pnet_san_bug20", san_path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    with tempfile.TemporaryDirectory() as sdir:
        test_unl = os.path.join(sdir, "win_console.unl")
        with open(test_unl, "w", encoding="utf-8") as uf:
            uf.write(
                '<?xml version="1.0" encoding="utf-8"?>'
                '<lab name="t" id="11111111-2222-3333-4444-555555555555" version="1">'
                '<topology><nodes>'
                '<node id="10" name="Corp-PC2" type="qemu" template="win" '
                'qemu_options="-machine type=pc,accel=kvm -cpu host,+fsgsbase -vga std -usbdevice tablet">'
                '</node></nodes></topology></lab>'
            )
        mod.sanitize_unl_file(test_unl, backup_root=sdir)
        san_xml = open(test_unl, "r", encoding="utf-8").read()
        if "-vga none" in san_xml or "-nographic" in san_xml or ("-vga qxl" not in san_xml and "-vga std" not in san_xml):
            return False, f"sanitize-labs stripped graphical -vga from win node omitting console: {san_xml}"

    return True, "Windows templates (win/win10/win11/winserver), sanitizer console & wrapper Hyper-V enlightenments verified"


def test_opt24_ebtables_gw_guard():
    """Test 23: Verify pnet0 ebtables Gateway-MAC Spoof & DHCP Server Guard (Bug 13)."""
    ovf_script = "/usr/local/sbin/pnet-post-ovfstartup.sh"
    if not os.path.isfile(ovf_script):
        return False, f"{ovf_script} missing"
    src = open(ovf_script, "r", encoding="utf-8", errors="ignore").read()
    for req in ("PNETLAB-GW-GUARD", "--arp-ip-src", "--ip-src", "--ip-sport 67", "route show default"):
        if req not in src:
            return False, f"{ovf_script} missing Bug 13 guard rule ({req})"

    if shutil.which("ebtables"):
        ok_l, out_l = run_cmd(["ebtables", "-t", "filter", "-L", "PNETLAB-GW-GUARD"])
        if not ok_l or "-j DROP" not in out_l:
            return False, f"Live ebtables chain PNETLAB-GW-GUARD missing/incomplete: {out_l}"
        ok_f, out_f = run_cmd(["ebtables", "-t", "filter", "-L", "FORWARD"])
        if not ok_f or "PNETLAB-GW-GUARD" not in out_f:
            return False, f"ebtables FORWARD missing jump to PNETLAB-GW-GUARD (FORWARD={out_f!r})"

    return True, "ebtables PNETLAB-GW-GUARD (dynamic gateway ARP/IP + UDP/67) script & live filter verified"


def test_opt25_telemetryd_health():
    """Test 24: Verify pnq-telemetryd DB read/write health."""
    ok_ta, out_ta = run_cmd(["systemctl", "is-active", "pnq-telemetryd.service"])
    if ok_ta and out_ta == "active":
        ok_j, out_j = run_cmd(["journalctl", "-u", "pnq-telemetryd.service", "-n", "20", "--no-pager"])
        if ok_j and "attempt to write a readonly database" in out_j:
            ok_j_recent, out_jr = run_cmd(["journalctl", "-u", "pnq-telemetryd.service", "--since", "5 minutes ago", "--no-pager"])
            if ok_j_recent and "attempt to write a readonly database" in out_jr:
                return False, f"pnq-telemetryd reported recent readonly database error: {out_jr}"

    return True, "pnq-telemetryd telemetry DB health verified"


def test_opt26_config_scripts_parity():
    """Test 25: Verify hardened config_scripts overlay parity."""
    pkg_ov = "/usr/local/lib/pnet-azam-patches/overlays"
    if os.path.isdir(pkg_ov):
        for fname in ("config_vios.py", "config_viosl2.py", "config_asav.py", "config_vtedge.py", "config_c8000vcm.py", "config_csr1000v.py", "config_cat9kv.py"):
            sp = os.path.join(pkg_ov, fname)
            dp = os.path.join("/opt/unetlab/config_scripts", fname)
            if os.path.isfile(sp) and os.path.isfile(dp):
                if open(sp, "rb").read() != open(dp, "rb").read():
                    return False, f"Config overlay drift on {dp}"

    return True, "config_scripts overlay parity verified"


def test_opt27_templates_prep_and_iol_nvram():
    """Test 26: Verify vios/ftd7/cat9k*/asav/docker templates, cat9k prep XML & 8.4.x IOL NVRAM scripts (Bugs 19,23,24,25,26)."""
    try:
        import yaml as _yaml
    except ImportError:
        return False, "PyYAML missing"

    checks = [
        ("intel/vios.yml", {"qemu_nic": "e1000", "shutdown": 1}),
        ("intel/viosl2.yml", {"qemu_nic": "e1000", "shutdown": 1}),
        ("intel/asav.yml", {"shutdown": 1}),
        ("intel/cat9kv.yml", {"shutdown": 1, "cpulimit": 0}),
        ("intel/cat9kvuadp.yml", {"shutdown": 1}),
        ("intel/cat9kvq200.yml", {"shutdown": 1}),
        ("intel/c9800cl.yml", {"shutdown": 1}),
    ]
    for rel, expected in checks:
        fp = f"/opt/unetlab/html/templates/{rel}"
        if not os.path.isfile(fp):
            continue
        data = _yaml.safe_load(open(fp, "r", encoding="utf-8", errors="ignore").read()) or {}
        for k, v in expected.items():
            if data.get(k) != v:
                return False, f"{fp} {k}={data.get(k)!r}, expected {v!r}"

    dev_checks = [
        ("device/docker.yml", {"mtu": 1500, "console_2nd": "telnet"}),
        ("device/vios.yml", {"first_nic": "e1000"}),
    ]
    for rel, expected in dev_checks:
        fp = f"/opt/unetlab/html/templates/{rel}"
        if not os.path.isfile(fp):
            continue
        data = _yaml.safe_load(open(fp, "r", encoding="utf-8", errors="ignore").read()) or {}
        for k, v in expected.items():
            val = data.get(k)
            actual = val.get("value") if isinstance(val, dict) else val
            if actual != v:
                return False, f"{fp} {k}.value={actual!r}, expected {v!r}"

    ftd_p = "/opt/unetlab/html/templates/intel/ftd7.yml"
    if os.path.isfile(ftd_p):
        ftd_d = _yaml.safe_load(open(ftd_p, "r", encoding="utf-8", errors="ignore").read()) or {}
        en = ftd_d.get("eth_name") or []
        if not isinstance(en, list) or len(en) < 4 or "Gi0/0" not in str(en[2]):
            return False, f"{ftd_p} eth_name missing FTDv Gi0/0 Data1 mapping at eth2: {en}"

    for c9 in ("prep_cat9kv.sh", "init_cat9kv.sh", "prep_cat9kvuadp.sh", "init_cat9kvuadp.sh", "prep_cat9kvq200.sh", "init_cat9kvq200.sh"):
        c9p = f"/opt/unetlab/config_scripts/{c9}"
        if os.path.isfile(c9p):
            c9src = open(c9p, "r", encoding="utf-8", errors="ignore").read()
            if "$(seq 1 25)" in c9src and "<port_count>25</port_count>" not in c9src:
                return False, f"{c9p} has $(seq 1 25) without <port_count>25</port_count> (Bug 23)"

    fix_iol = "/opt/unetlab/scripts/fix_iol_nvram.sh"
    rec_iol = "/opt/unetlab/scripts/recover_iol_nvram.sh"
    for ip in (fix_iol, rec_iol):
        if not os.path.isfile(ip) or not os.access(ip, os.X_OK):
            return False, f"{ip} missing or not executable"
        isrc = open(ip, "r", encoding="utf-8", errors="ignore").read()
        if "[0-9]+/[0-9]+/nvram_" not in isrc and "([0-9]+/[0-9]+|" not in isrc:
            return False, f"{ip} missing 8.4.x numeric /tmp/<session>/<node_session> regex (Bug 26)"

    if os.path.isfile("/opt/unetlab/addons/iol/bin/CiscoIOUKeygen3.py"):
        iourc_p = "/opt/unetlab/addons/iol/bin/iourc"
        if not os.path.isfile(iourc_p) or "[license]" not in open(iourc_p, "r", encoding="utf-8", errors="ignore").read():
            return False, f"{iourc_p} missing or lacks [license] entry (Bug 7)"

    return True, "Templates (vios/ftd7/asav/cat9k/docker), cat9k XML port_count & 8.4.x IOL NVRAM/iourc verified"


def test_opt28_sanitizer_v11_and_master_orphan_reaper():
    """Test 27: Verify sanitizer v14 IOL VTP, lock GC, stale Master tmp cleanup (Bugs 15,21,26) & Master IOL reaper (Bug 20)."""
    san_path = "/usr/local/bin/pnet-sanitize-labs.py"
    spec = importlib.util.spec_from_file_location("pnet_san_v11", san_path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    if getattr(mod, "SANITIZER_VERSION", 0) < 14:
        return False, f"SANITIZER_VERSION is {getattr(mod, 'SANITIZER_VERSION', None)}, expected >= 14"

    with tempfile.TemporaryDirectory() as sdir:
        l2_cfg = "hostname SW1\n!\ninterface Ethernet0/0\n switchport mode trunk\n!\nvlan 10\n name USERS\n!\nend\n"
        l2_b64 = base64.b64encode(l2_cfg.encode("utf-8")).decode("ascii")
        unl_p = os.path.join(sdir, "iol_vtp.unl")
        with open(unl_p, "w", encoding="utf-8") as uf:
            uf.write(
                '<?xml version="1.0" encoding="utf-8"?>'
                '<lab name="iol" id="11111111-2222-3333-4444-555555555555" version="1">'
                '<topology><nodes>'
                '<node id="1" name="SW1" type="iol" template="iol" image="i86bi_LinuxL2-AdvEnterpriseK9-M_152_May_2018.bin" config="1"/>'
                '</nodes></topology>'
                '<objects><configs>'
                f'<config id="1">{l2_b64}</config>'
                '</configs></objects></lab>'
            )
        mod.sanitize_unl_file(unl_p, backup_root=None)
        import xml.etree.ElementTree as _ET
        root = _ET.parse(unl_p).getroot()
        c_out = base64.b64decode(root.find(".//config").text).decode("utf-8")
        if "vtp mode transparent" not in c_out:
            return False, f"sanitizer v11 failed to inject vtp mode transparent into IOL L2 config: {c_out!r}"
        # Idempotency check
        if mod.sanitize_unl_file(unl_p, backup_root=None):
            return False, "sanitizer v11 was not idempotent on IOL L2 config"

        # Stale unlocked .lock.flock GC check vs actively locked file
        import fcntl as _fcntl
        stale_lk = os.path.join(sdir, "stale.unl.lock.flock")
        active_lk = os.path.join(sdir, "active.unl.lock.flock")
        open(stale_lk, "w").close()
        open(active_lk, "w").close()
        old_t = time.time() - 600
        os.utime(stale_lk, (old_t, old_t))
        os.utime(active_lk, (old_t, old_t))
        act_fp = open(active_lk, "r+")
        _fcntl.flock(act_fp.fileno(), _fcntl.LOCK_EX | _fcntl.LOCK_NB)
        try:
            removed = mod._cleanup_stale_lab_locks(sdir, min_age_sec=300)
        finally:
            _fcntl.flock(act_fp.fileno(), _fcntl.LOCK_UN)
            act_fp.close()
        if removed != 1 or os.path.exists(stale_lk) or not os.path.exists(active_lk):
            return False, f"stale lock GC behaved incorrectly (removed={removed}, stale_exists={os.path.exists(stale_lk)}, active_exists={os.path.exists(active_lk)})"

    orphan_py = "/usr/local/bin/pnet-sat-orphan-cleanup.py"
    spec_o = importlib.util.spec_from_file_location("pnet_orph_test", orphan_py)
    mod_o = importlib.util.module_from_spec(spec_o)
    spec_o.loader.exec_module(mod_o)
    if not hasattr(mod_o, "find_master_iol_orphans") or not hasattr(mod_o, "_get_master_running_iol_sessions"):
        return False, f"{orphan_py} missing Master safe IOL orphan reaper functions (Bug 20)"
    import sqlite3 as _sq
    with tempfile.TemporaryDirectory() as dbd:
        db_p = os.path.join(dbd, "pnetlab.db")
        con = _sq.connect(db_p)
        con.execute("CREATE TABLE node_sessions (node_session_id INTEGER, node_session_lab INTEGER, node_session_type TEXT, node_session_running INTEGER)")
        con.execute("INSERT INTO node_sessions VALUES (42, 7, 'iol', 1)")
        con.execute("INSERT INTO node_sessions VALUES (43, 7, 'iol', 0)")
        con.commit()
        con.close()
        running = mod_o._get_master_running_iol_sessions(db_p)
        if running != {(7, 42)}:
            return False, f"_get_master_running_iol_sessions returned {running!r}, expected {{(7, 42)}}"

    return True, "Sanitizer v11 (IOL VTP transparent & stale lock GC) and Master IOL orphan reaper logic verified"


def test_opt29_pending_templates_and_wrapper():
    """Test 28: Verify Cat9Kv/ASAv/vIOSL2/IOL/NetDevOps/Linux templates and wrapper flags."""
    try:
        import yaml as _yaml
    except ImportError:
        return False, "PyYAML missing"

    checks = [
        ("intel/cat9kv.yml", {"ram": 18432, "cpulimit": 0, "shutdown": 1, "qemu_nic": "virtio-net-pci"}),
        ("intel/cat9kvuadp.yml", {"ram": 18432, "cpulimit": 0, "shutdown": 1, "qemu_nic": "virtio-net-pci"}),
        ("intel/cat9kvq200.yml", {"ram": 18432, "cpulimit": 0, "shutdown": 1, "qemu_nic": "virtio-net-pci"}),
        ("intel/asav.yml", {"ram": 2048, "cpu": 1, "shutdown": 1, "qemu_nic": "virtio-net-pci"}),
        ("intel/iol.yml", {"ram": 512, "nvram": 1024}),
        ("intel/i86bi_linux.yml", {"ram": 512, "nvram": 1024}),
        ("intel/iol2.yml", {"ram": 512, "nvram": 1024}),
        ("intel/netdevops.yml", {"ram": 2048, "mtu": 1500, "console_2nd": "telnet"}),
        ("intel/linux.yml", {"ram": 2048, "qemu_nic": "virtio-net-pci"}),
    ]
    for rel, expected in checks:
        fp = f"/opt/unetlab/html/templates/{rel}"
        if not os.path.isfile(fp):
            continue
        data = _yaml.safe_load(open(fp, "r", encoding="utf-8", errors="ignore").read()) or {}
        for k, v in expected.items():
            if data.get(k) != v:
                return False, f"{fp} {k}={data.get(k)!r}, expected {v!r}"
        if rel in ("intel/cat9kv.yml", "intel/cat9kvuadp.yml", "intel/cat9kvq200.yml", "intel/asav.yml", "intel/linux.yml"):
            qo = str(data.get("qemu_options") or "")
            if "-cpu host,+invtsc,migratable=no" not in qo:
                return False, f"{fp} missing -cpu host,+invtsc,migratable=no: {qo}"
            if rel in ("intel/cat9kv.yml", "intel/cat9kvuadp.yml", "intel/cat9kvq200.yml", "intel/linux.yml") and "virtio-balloon-pci" not in qo:
                return False, f"{fp} missing virtio-balloon-pci: {qo}"
        if rel == "intel/asav.yml":
            qo = str(data.get("qemu_options") or "")
            if "-display none" in qo or "-serial mon:stdio" in qo:
                return False, f"{fp} retains redundant -display none / -serial mon:stdio: {qo}"

    xrdvr_p = "/opt/unetlab/html/templates/intel/xrdvr.yml"
    if os.path.isfile(xrdvr_p):
        xd = _yaml.safe_load(open(xrdvr_p, "r", encoding="utf-8", errors="ignore").read()) or {}
        xqo = str(xd.get("qemu_options") or "")
        if "virtio-balloon-pci" not in xqo:
            return False, f"{xrdvr_p} missing virtio-balloon-pci fix: {xqo}"

    for vj_rel in ("amd/vjunosevo.yml", "amd/vjunosevo23.yml"):
        vjp = f"/opt/unetlab/html/templates/{vj_rel}"
        if os.path.isfile(vjp):
            vjd = _yaml.safe_load(open(vjp, "r", encoding="utf-8", errors="ignore").read()) or {}
            vjqo = str(vjd.get("qemu_options") or "")
            if "svm=on" in vjqo or "svm=off" in vjqo:
                return False, f"{vjp} retains invalid -machine svm= flag: {vjqo}"

    viosl2_p = "/opt/unetlab/html/templates/intel/viosl2.yml"
    if os.path.isfile(viosl2_p):
        v2_d = _yaml.safe_load(open(viosl2_p, "r", encoding="utf-8", errors="ignore").read()) or {}
        if "qemu_version" in v2_d:
            return False, f"{viosl2_p} retains stale qemu_version={v2_d.get('qemu_version')!r}"

    # Verify runtime wrapper behavior for cat9kv & linux guests
    wrapper = "/usr/local/bin/pnet-qemu-wrapper"
    with tempfile.TemporaryDirectory() as tmpdir:
        wcopy = os.path.join(tmpdir, "qemu-system-x86_64")
        rcopy = os.path.join(tmpdir, "qemu-system-x86_64.real")
        shutil.copy2(wrapper, wcopy)
        os.chmod(wcopy, 0o755)
        with open(rcopy, "w", encoding="utf-8") as rf:
            rf.write("#!/bin/sh\nif [ \"$1\" = \"--version\" ]; then echo 'QEMU emulator version 10.2.1'; exit 0; fi\nprintf '%s\\n' \"$@\"\n")
        os.chmod(rcopy, 0o755)

        for label, drv_path, extra in (
            ("cat9kvuadp-17.18.02", "/opt/unetlab/addons/qemu/cat9kvuadp-17.18.02/virtioa.qcow2", ("-nographic",)),
            ("linux-alpine-base-3.23.3", "/opt/unetlab/addons/qemu/linux-alpine-base-3.23.3/virtioa.qcow2", ("-nographic",)),
        ):
            nd = os.path.join(tmpdir, label)
            os.makedirs(nd, exist_ok=True)
            res = subprocess.run(
                [wcopy, *extra, "-m", "512", "-hda", drv_path,
                 "-device", "virtio-net-pci,netdev=net0", "-netdev", "tap,id=net0,ifname=vunl8_0,script=no"],
                cwd=nd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, check=True, timeout=15
            )
            args = res.stdout.splitlines()
            if "-cpu" not in args or "+invtsc" not in args[args.index("-cpu") + 1]:
                return False, f"{label}: wrapper missing -cpu host,+invtsc injection: {args}"
            if not any("virtio-balloon-pci" in a and "free-page-reporting=on" in a for a in args):
                return False, f"{label}: wrapper missing free-page-reporting=on: {args}"

    return True, "Templates (cat9k*/asav/viosl2/iol/netdevops/linux) & wrapper Cat9Kv/Linux flags verified"


def test_opt30_splunk_pnet_readiness():
    """Test 29: Verify splunk:9.4 image (USER root + iproute2 + non-root status hook) & manifest SHA."""
    if not shutil.which("docker"):
        return False, "docker CLI missing"
    ok_ins, out_ins = run_cmd(["docker", "image", "inspect", "splunk:9.4", "--format", "{{.Config.User}}|{{index .Config.Labels \"org.azamlabs.pnet_splunk_patched\"}}"])
    if not ok_ins:
        return False, f"splunk:9.4 image missing: {out_ins}"
    user_val, label_val = (out_ins.split("|", 1) + [""])[:2]
    if user_val.strip() not in ("", "root", "0") or label_val.strip() not in ("2",):
        return False, f"splunk:9.4 not patched v2 for PNetLab (user={user_val!r}, label={label_val!r})"
    ok_r, out_r = run_cmd(["docker", "run", "--rm", "--entrypoint", "/bin/sh", "splunk:9.4", "-c", "ip -V && chmod +x /node_shell.sh && test -x /opt/splunk/bin/splunk.real && test -x /sbin/pnet-entrypoint.sh"], timeout=20)
    if not ok_r:
        return False, f"splunk:9.4 runtime ip/chmod/splunk.real check failed: {out_r}"
    manifest_p = "/opt/unetlab/scripts/docker-template-manifest.sha256"
    spl_yml = "/opt/unetlab/html/templates/intel/splunk.yml"
    if os.path.isfile(manifest_p) and os.path.isfile(spl_yml):
        import hashlib
        cur_sha = hashlib.sha256(open(spl_yml, "rb").read()).hexdigest()
        man_txt = open(manifest_p, "r", encoding="utf-8", errors="ignore").read()
        if cur_sha not in man_txt:
            return False, f"{spl_yml} sha256 {cur_sha} missing from docker-template-manifest.sha256"
    return True, "splunk:9.4 PNetLab v2 image (USER root + iproute2 + status wrapper) & manifest SHA verified"


def test_opt31_sanitizer_v12_cert_polish():
    """Test 30: Verify sanitizer v14 (Cat9Kv/ISE cpu+cpulimit, IOL ram 512, Windows qxl/virtio)."""
    san_path = "/usr/local/bin/pnet-sanitize-labs.py"
    spec = importlib.util.spec_from_file_location("pnet_san_v14", san_path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    if getattr(mod, "SANITIZER_VERSION", 0) < 14:
        return False, f"SANITIZER_VERSION is {getattr(mod, 'SANITIZER_VERSION', None)}, expected >= 14"

    with tempfile.TemporaryDirectory() as sdir:
        unl_p = os.path.join(sdir, "cert_polish.unl")
        with open(unl_p, "w", encoding="utf-8") as uf:
            uf.write(
                '<?xml version="1.0" encoding="utf-8"?>'
                '<lab name="cert" id="22222222-3333-4444-5555-666666666666" version="1">'
                '<topology><nodes>'
                '<node id="1" name="SW1" type="iol" template="iol" image="x86_64_crb_linux_l2.bin" ram="1024"/>'
                '<node id="2" name="C9K" type="qemu" template="cat9kvuadp" ram="18432" cpu="4" cpulimit="1" qemu_nic="virtio-net-pci" qemu_options="-machine type=pc,accel=kvm -vga none -nographic"/>'
                '<node id="3" name="ISE1" type="qemu" template="ise" ram="8192" cpu="2" cpulimit="1" console="telnet" qemu_nic="" qemu_options="-machine type=pc,accel=kvm -cpu host -vga none -nographic"/>'
                '<node id="4" name="DC1" type="qemu" template="winserver" image="winserver-S2012-R2-x64-adcs" ram="4096" cpu="2" console="vnc" qemu_nic="virtio-net-pci" qemu_options="-machine type=pc,accel=kvm -cpu host -vga std -usbdevice tablet"/>'
                '</nodes></topology></lab>'
            )
        mod.sanitize_unl_file(unl_p, backup_root=None)
        import xml.etree.ElementTree as _ET
        root = _ET.parse(unl_p).getroot()
        by_id = {n.get("id"): n for n in root.findall(".//node")}
        if by_id["1"].get("ram") != "512":
            return False, f"IOL ram={by_id['1'].get('ram')}, expected 512"
        if by_id["2"].get("cpulimit") != "0" or "-cpu host,+invtsc,migratable=no" not in (by_id["2"].get("qemu_options") or ""):
            return False, f"Cat9K not optimized cleanly: {by_id['2'].attrib}"
        if by_id["3"].get("cpu") != "4" or by_id["3"].get("ram") != "16384" or by_id["3"].get("cpulimit") != "0" or by_id["3"].get("qemu_nic") != "virtio-net-pci":
            return False, f"ISE not normalized cleanly: {by_id['3'].attrib}"
        if by_id["4"].get("qemu_nic") != "e1000" or "-vga qxl" not in (by_id["4"].get("qemu_options") or ""):
            return False, f"Winserver not polished cleanly: {by_id['4'].attrib}"
        if mod.sanitize_unl_file(unl_p, backup_root=None):
            return False, "sanitizer v13 was not idempotent on cert_polish.unl"

    return True, "Sanitizer v13 (Cat9Kv, ISE, IOL ram 512, Windows QXL, Winserver e1000 & idempotency) verified"


def test_opt32_network_watcher_universal_fixes():
    """Test 31: Verify universal Network Watcher fixes, ECMP normalization, JS enhancements & DSCP/kbps daemon."""
    import glob as _glob
    bundles = [p for p in _glob.glob("/opt/unetlab/html/themes/*/islands/js/lab-shell.*.js") if not p.endswith((".orig", ".tmp", ".bak"))]
    if not bundles or not any("/* AZAM-PATCH:NW-NORM */" in open(b, "r", encoding="utf-8", errors="ignore").read() for b in bundles):
        return False, "lab-shell.*.js missing /* AZAM-PATCH:NW-NORM */ ECMP interface normalization"
    css_files = [p for p in _glob.glob("/opt/unetlab/html/themes/*/css/pnetlab-network-watcher.css") if not p.endswith(".orig")]
    if not css_files or not any("/* AZAM-PATCH:NW-CSS */" in open(c, "r", encoding="utf-8", errors="ignore").read() for c in css_files):
        return False, "pnetlab-network-watcher.css missing /* AZAM-PATCH:NW-CSS */ responsive override cleanup"
    enh_js = "/opt/unetlab/html/themes/default/js/pnetlab-network-watcher-enhancements.js"
    idx_html = "/opt/unetlab/html/themes/default/index.html"
    if not os.path.isfile(enh_js) or "pnetlab-network-watcher-enhancements.js" not in open(idx_html, "r", encoding="utf-8", errors="ignore").read():
        return False, "Network Watcher enhancements JS missing or unregistered in themes/default/index.html"
    lwd = "/opt/unetlab/scripts/pnetlab-linkwatchd.py"
    if os.path.isfile(lwd):
        ltxt = open(lwd, "r", encoding="utf-8", errors="ignore").read()
        if "# AZAM-PATCH:NW-DAEMON" not in ltxt:
            return False, "pnetlab-linkwatchd.py missing # AZAM-PATCH:NW-DAEMON"
        sys.path.insert(0, "/opt/unetlab/scripts")
        spec = importlib.util.spec_from_file_location("pnet_lwd_test", lwd)
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        # Synthetic Ethernet(14) + IPv4 with TOS=0xb8 (DSCP EF=46)
        pkt = b"\x00"*12 + b"\x08\x00" + bytes([0x45, 0xb8]) + b"\x00\x3c" + b"\x00"*4 + b"\x40\x01\x00\x00" + b"\x0a\x01\x01\x01\x0a\x01\x01\x02" + b"\x08\x00\x00\x00" + b"\x00"*16
        samp = mod.describe_packet(pkt, 60)
        if samp.get("dscp") != "EF":
            return False, f"describe_packet DSCP expected 'EF', got {samp}"
    return True, "Network Watcher UI/ECMP/CSS/enhancements + DSCP/kbps daemon verified"


def test_opt33_protocol_inspector_universal_fixes():
    """Test 32: Verify universal Protocol Inspector fixes, ECMP data-netid, CSS & IPv6/QinQ decoder."""
    import glob as _glob
    bundles = [p for p in _glob.glob("/opt/unetlab/html/themes/*/islands/js/lab-shell.*.js") if not p.endswith((".orig", ".tmp", ".bak"))]
    if not bundles or not any("/* AZAM-PATCH:PI-NETID */" in open(b, "r", encoding="utf-8", errors="ignore").read() for b in bundles):
        return False, "lab-shell.*.js missing /* AZAM-PATCH:PI-NETID */"
    chunks = [p for p in _glob.glob("/opt/unetlab/html/themes/*/islands/js/chunk.*.js") if not p.endswith((".orig", ".tmp", ".bak")) and "/pnq-prototrace.php" in open(p, "r", encoding="utf-8", errors="ignore").read()]
    if not chunks or not any("/* AZAM-PATCH:PI-ECMP */" in open(c, "r", encoding="utf-8", errors="ignore").read() for c in chunks):
        return False, "Protocol Inspector chunk.*.js missing /* AZAM-PATCH:PI-ECMP */"
    enh_js = "/opt/unetlab/html/themes/default/js/pnetlab-protocol-inspector-enhancements.js"
    idx_html = "/opt/unetlab/html/themes/default/index.html"
    if not os.path.isfile(enh_js) or "pnetlab-protocol-inspector-enhancements.js" not in open(idx_html, "r", encoding="utf-8", errors="ignore").read():
        return False, "Protocol Inspector enhancements JS missing or unregistered in index.html"
    dec_p = "/opt/unetlab/scripts/pnet_protodecode.py"
    if os.path.isfile(dec_p):
        import socket as _sock, struct as _st
        spec = importlib.util.spec_from_file_location("pnet_pi_dec_test", dec_p)
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        # IPv6 + QinQ (0x88A8 -> 0x8100 -> 0x86DD) BGP OPEN test
        open_body = _st.pack("!BHH4sB", 4, 65010, 180, _sock.inet_aton("10.0.0.1"), 0)
        bgp_msg = b"\xff"*16 + _st.pack("!HB", 19 + len(open_body), 1) + open_body
        tcp_hdr = _st.pack("!HHIIBBHHH", 50000, 179, 0, 0, 5 << 4, 0x18, 0, 0, 0) + bgp_msg
        ip6 = _st.pack("!IHBB", 0x60000000, len(tcp_hdr), 6, 64) + _sock.inet_pton(_sock.AF_INET6, "2001:db8::1") + _sock.inet_pton(_sock.AF_INET6, "2001:db8::2")
        qinq = b"\x00"*12 + _st.pack("!HHHH", 0x88A8, 100, 0x8100, 200) + b"\x86\xdd" + ip6 + tcp_hdr
        evs = mod.make_decoder("bgp")(qinq, len(qinq), True, 1000.0)
        if not evs or evs[0].get("label") != "OPEN":
            return False, f"IPv6+QinQ BGP decode failed: {evs}"
    return True, "Protocol Inspector UI/ECMP/QinQ + IPv6 BGP/OSPFv3 decoder verified"


def test_opt34_topology_overlays_universal_fixes():
    """Test 33: Verify universal Topology Overlays UI clearance, ECMP a_if/b_if, EOS/FRR/IPv6 & Light CSS."""
    import glob as _glob
    bundles = [p for p in _glob.glob("/opt/unetlab/html/themes/*/islands/js/lab-shell.*.js") if not p.endswith((".orig", ".tmp", ".bak"))]
    if not bundles or not any("/* AZAM-PATCH:OV-TOP */" in open(b, "r", encoding="utf-8", errors="ignore").read() for b in bundles):
        return False, "lab-shell.*.js missing /* AZAM-PATCH:OV-TOP */"
    if not any("/* AZAM-PATCH:OV-FRESH */" in open(b, "r", encoding="utf-8", errors="ignore").read() for b in bundles):
        return False, "lab-shell.*.js missing /* AZAM-PATCH:OV-FRESH */"
    enh_js = "/opt/unetlab/html/themes/default/js/pnetlab-topology-overlays-enhancements.js"
    idx_html = "/opt/unetlab/html/themes/default/index.html"
    if not os.path.isfile(enh_js) or "pnetlab-topology-overlays-enhancements.js" not in open(idx_html, "r", encoding="utf-8", errors="ignore").read():
        return False, "Topology Overlays enhancements JS missing or unregistered in index.html"
    sp = "/usr/local/lib/pnet-azam-patches/scripts/patch-topology-overlays.py"
    if os.path.isfile(sp):
        ok_s, out_s = run_cmd([sys.executable, sp, "--check"])
        if not ok_s:
            return False, f"patch-topology-overlays.py --check failed: {out_s}"
    return True, "Topology Overlays UI clearance, parallel ECMP a_if/b_if & EOS/FRR/IPv6 verified"


def test_opt35_bgp_waterfall_universal_fixes():
    """Test 34: Verify universal BGP Waterfall UI z-index/Light CSS, IPv6/EOS/FRR/Confed parser & enhancements."""
    enh_js = "/opt/unetlab/html/themes/default/js/pnetlab-bgp-waterfall-enhancements.js"
    idx_html = "/opt/unetlab/html/themes/default/index.html"
    if not os.path.isfile(enh_js) or "pnetlab-bgp-waterfall-enhancements.js" not in open(idx_html, "r", encoding="utf-8", errors="ignore").read():
        return False, "BGP Waterfall enhancements JS missing or unregistered in index.html"
    css_p = "/opt/unetlab/html/themes/default/css/pnetlab-bgp-waterfall.css"
    if os.path.isfile(css_p) and "/* AZAM-PATCH:BW-CSS */" not in open(css_p, "r", encoding="utf-8", errors="ignore").read():
        return False, "pnetlab-bgp-waterfall.css missing /* AZAM-PATCH:BW-CSS */"
    bp = "/opt/unetlab/scripts/pnet_bgpparse.py"
    if os.path.isfile(bp):
        ok_b, out_b = run_cmd([sys.executable, bp], timeout=15)
        if not ok_b:
            return False, f"pnet_bgpparse.py self-test failed: {out_b}"
    sp = "/usr/local/lib/pnet-azam-patches/scripts/patch-bgp-waterfall.py"
    if os.path.isfile(sp):
        ok_s, out_s = run_cmd([sys.executable, sp, "--check"])
        if not ok_s:
            return False, f"patch-bgp-waterfall.py --check failed: {out_s}"
    return True, "BGP Waterfall Light/z-index CSS, IPv6/EOS/FRR/Confed parser & enhancements verified"


def test_opt36_rack_view_universal_fixes():
    """Test 35: Verify universal Rack View z-index/Light CSS, per-lab scoping, multi-vendor layout & enhancements."""
    enh_js = "/opt/unetlab/html/themes/default/js/pnetlab-rack-view-enhancements.js"
    idx_html = "/opt/unetlab/html/themes/default/index.html"
    if not os.path.isfile(enh_js) or "pnetlab-rack-view-enhancements.js" not in open(idx_html, "r", encoding="utf-8", errors="ignore").read():
        return False, "Rack View enhancements JS missing or unregistered in index.html"
    css_p = "/opt/unetlab/html/themes/default/css/pnetlab-topology-overlay.css"
    if os.path.isfile(css_p) and "/* AZAM-PATCH:RK-CSS */" not in open(css_p, "r", encoding="utf-8", errors="ignore").read():
        return False, "pnetlab-topology-overlay.css missing /* AZAM-PATCH:RK-CSS */"
    rp = "/opt/unetlab/scripts/pnet_racklayout.py"
    if os.path.isfile(rp):
        ok_r, out_r = run_cmd([sys.executable, rp], timeout=15)
        if not ok_r:
            return False, f"pnet_racklayout.py self-test failed: {out_r}"
    sp = "/usr/local/lib/pnet-azam-patches/scripts/patch-rack-view.py"
    if os.path.isfile(sp):
        ok_s, out_s = run_cmd([sys.executable, sp, "--check"])
        if not ok_s:
            return False, f"patch-rack-view.py --check failed: {out_s}"
    rk_js = open(enh_js, "r", encoding="utf-8", errors="ignore").read()
    if "enrichCables" not in rk_js or "__pnqRkOpenTab" not in rk_js:
        return False, "pnetlab-rack-view-enhancements.js missing V2 cable tooltip or themed Open-in-tab helper"
    return True, "Rack View Light/Solarized SVG, cable tooltips, per-lab scoping & multi-vendor layout verified"


def test_opt37_native_panels_universal_fixes():
    """Test 36: Verify Remaining Native Panels UI/CSS/JS, Dual-Stack/Jumbo Validation & Captures PCAP controls."""
    enh_css = "/opt/unetlab/html/themes/default/css/pnetlab-native-panels.css"
    enh_js = "/opt/unetlab/html/themes/default/js/pnetlab-native-panels-enhancements.js"
    idx_html = "/opt/unetlab/html/themes/default/index.html"
    for fp, label in ((enh_css, "pnetlab-native-panels.css"), (enh_js, "pnetlab-native-panels-enhancements.js")):
        if not os.path.isfile(fp) or os.path.basename(fp) not in open(idx_html, "r", encoding="utf-8", errors="replace").read():
            return False, f"{label} missing or unregistered in index.html"
    cap_js = "/opt/unetlab/html/console/captures-init.js"
    if os.path.isfile(cap_js):
        cap_txt = open(cap_js, "r", encoding="utf-8", errors="replace").read()
        if "/* AZAM-PATCH:CAPTURES-ENH */" not in cap_txt or "/* AZAM-PATCH:CAPTURES-ENH-V2 */" not in cap_txt:
            return False, "captures-init.js missing /* AZAM-PATCH:CAPTURES-ENH */ or V2 boot-retry"
    np_js = open(enh_js, "r", encoding="utf-8", errors="replace").read()
    if "pnq-roce-toolbar" not in np_js or '.pnq-nh-iconbtn[aria-label="Close"]' not in np_js:
        return False, "pnetlab-native-panels-enhancements.js missing V2 RoCE sibling toolbar or NH Close selector"
    vp = "/opt/unetlab/scripts/pnet_validation_transport.py"
    if os.path.isfile(vp):
        spec = importlib.util.spec_from_file_location("pnet_validation_transport", vp)
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        if not mod.allowed_command("ping 2001:db8::1 -c 3 -s 8972 -D"):
            return False, "pnet_validation_transport.allowed_command rejected IPv6 + Jumbo MTU ping"
        if not mod.allowed_command("trace 2001:db8::2 -m 8 -q 1"):
            return False, "pnet_validation_transport.allowed_command rejected IPv6 trace"
        if not mod.allowed_command("tcp connect 2001:db8::2 443"):
            return False, "pnet_validation_transport.allowed_command rejected IPv6 tcp connect"
        if mod.allowed_command("ping 127.0.0.1;id -c 1 -s 64"):
            return False, "pnet_validation_transport.allowed_command failed injection guard"
    sp = "/usr/local/lib/pnet-azam-patches/scripts/patch-native-panels.py"
    if os.path.isfile(sp):
        ok_s, out_s = run_cmd([sys.executable, sp, "--check"])
        if not ok_s:
            return False, f"patch-native-panels.py --check failed: {out_s}"
    return True, "Native Panels CSS/JS, Dual-Stack/Jumbo Validation & Captures PCAP controls verified"


TESTS = [
    ("Optimization 1: Storage & Disk I/O Wrapper & Diversions", test_opt1_qemu_wrapper_transformation),
    ("Optimization 2: Network Datapath & Bridge Offload", test_opt2_network_vhost_and_queues),
    ("Optimization 3: Upstream 8.4.x Static KSM & Zero Pages", test_opt3_ksm_static_zero_pages),
    ("Optimization 4: Lab Ingestion Watcher & Timer", test_opt5_automated_ingestion_watcher),
    ("Optimization 5: ARP Neighbor Table Scale", test_opt6_arp_neighbor_table_scale),
    ("Optimization 6: VFS Cache & 8.4.x Swappiness Retention", test_opt7_vfs_cache_retention),
    ("Optimization 7: Guacamole Low-Latency Daemon", test_opt8_guacamole_console),
    ("Optimization 8: Engine Database & WAL Ownership", test_opt9_engine_database_and_perms),
    ("Optimization 9: Docker Log Rotation & Overlay2", test_opt10_docker_logging_and_storage),
    ("Optimization 10: Legacy Udev Cleanliness & Initramfs", test_opt11_clean_udev_and_initramfs),
    ("Optimization 11: Sysctl, KVM, Masks, Host-Tune & Dracut", test_opt13_sysctl_hosts_networkd_dracut),
    ("Optimization 12: Post-Upgrade Self-Heal & Binary Checks", test_opt14_selfheal_and_webd_patches),
    ("Optimization 13: SSH PAM Hygiene & Cluster rrsync Wrapper", test_opt15_ssh_pam_and_rrsync_wrapper),
    ("Optimization 14: LVM /dev/nbd Isolation & Role Services", test_opt16_lvm_nbd_isolation_and_role_hygiene),
    ("Optimization 15: Boot Coredump, Apport & OVF Guards", test_opt17_boot_coredump_apport_ovfstartup),
    ("Optimization 16: IOSv No-Shutdown & Config Scripts Integrity", test_opt18_vios_noshut_and_config_scripts),
    ("Optimization 17: 8.4.x Cluster UI & Sat Orphan Cleanup", test_opt18_cluster_ui_and_sat_orphan_cleanup),
    ("Optimization 18: Cisco ISE VirtIO Initramfs & Template", test_opt19_ise_virtio_and_template),
    ("Optimization 19: SD-WAN Templates, Wrapper & Config Scripts", test_opt20_sdwan_optimization),
    ("Optimization 20: WLC/AP/WiFi Tuning, Wrapper & Lock Debounce", test_opt21_wlc_and_ap_optimization),
    ("Optimization 21: cVAP cidata & Cluster Placement", test_opt22_cidata_and_cluster_placement_fixes),
    ("Optimization 22: Windows KVM Enlightenments & Template Tuning", test_opt23_windows_kvm_hv_optimization),
    ("Optimization 23: pnet0 ebtables Gateway & DHCP Guard (Bug 13)", test_opt24_ebtables_gw_guard),
    ("Optimization 24: Telemetry DB Health", test_opt25_telemetryd_health),
    ("Optimization 25: Config Scripts Overlay Parity", test_opt26_config_scripts_parity),
    ("Optimization 26: Templates, Cat9k XML & 8.4.x IOL NVRAM (Bugs 19, 23-26)", test_opt27_templates_prep_and_iol_nvram),
    ("Optimization 27: Sanitizer v11 VTP/Lock GC & Master IOL Reaper", test_opt28_sanitizer_v11_and_master_orphan_reaper),
    ("Optimization 28: Pending Device Templates & Wrapper Flags", test_opt29_pending_templates_and_wrapper),
    ("Optimization 29: Splunk 9.4 PNetLab Root/iproute2 Image", test_opt30_splunk_pnet_readiness),
    ("Optimization 30: Sanitizer v12 Cert Track XML Polish", test_opt31_sanitizer_v12_cert_polish),
    ("Optimization 31: Universal Network Watcher Fixes & Telemetry", test_opt32_network_watcher_universal_fixes),
    ("Optimization 32: Universal Protocol Inspector Fixes & IPv6/VLAN", test_opt33_protocol_inspector_universal_fixes),
    ("Optimization 33: Universal Topology Overlays Fixes & ECMP/EOS/FRR", test_opt34_topology_overlays_universal_fixes),
    ("Optimization 34: Universal BGP Waterfall Fixes & IPv6/EOS/FRR/Confed", test_opt35_bgp_waterfall_universal_fixes),
    ("Optimization 35: Universal Rack View Fixes & Light/Multi-Vendor/Per-Lab", test_opt36_rack_view_universal_fixes),
    ("Optimization 36: Remaining Native Panels, Validation Dual-Stack/Jumbo & Captures", test_opt37_native_panels_universal_fixes),
]


def main():
    if any(a in ("-h", "--help") for a in sys.argv[1:]):
        print(__doc__.strip())
        print("Usage: python3 test-suite.py [--help]")
        return 0
    print("=" * 78)
    print(f" PNETLab 8.4.6 {len(TESTS)}-POINT OPTIMIZATION & PLATFORM HARDENING VERIFICATION SUITE")
    print("=" * 78)
    passed = 0
    for name, fn in TESTS:
        try:
            ok, msg = fn()
        except Exception as e:
            ok, msg = False, f"Unhandled exception: {e}"
        status = "\033[92m[PASS]\033[0m" if ok else "\033[91m[FAIL]\033[0m"
        print(f"{status} {name}")
        print(f"       -> {msg}")
        if ok:
            passed += 1

    print("=" * 78)
    print(f" RESULTS: {passed}/{len(TESTS)} Optimizations Verified. {len(TESTS) - passed} Failures.")
    print("=" * 78)
    return 0 if passed == len(TESTS) else 1


if __name__ == "__main__":
    sys.exit(main())
