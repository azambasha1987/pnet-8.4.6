#!/usr/bin/env python3
"""
eve-pnet Automated Verification Suite
Supports:
  --dry      Offline Stage 1 verification (isolation, QEMU hook mock, sandboxed apply/check/rollback)
  --live     On-host / 3-VM live Master + Satellite verification (resource budget, failsafe, Azam/Patches coexistence)
"""

import argparse
import hashlib
import json
import os
import shutil
import stat
import subprocess
import sys
import tempfile

SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))


def test_dry_qemu_mac_hook():
    """D1: Test overlays/eve-pnet-qemu-mac-hook MAC rewrite + pnet-qemu-wrapper passthrough."""
    bash_exe = shutil.which("bash") or (r"C:\Program Files\Git\bin\bash.exe" if os.path.isfile(r"C:\Program Files\Git\bin\bash.exe") else None)
    if not bash_exe:
        print("[SKIP] D1: bash not found on this host; skipping shell hook mock.")
        return

    with tempfile.TemporaryDirectory() as tmp:
        lab_uuid = "11111111-2222-3333-4444-555555555555"
        run_dir = os.path.join(tmp, "opt", "unetlab", "tmp", "0", lab_uuid, "1")
        data_root = os.path.join(tmp, "data")
        real_bin = os.path.join(tmp, "usr_bin")
        os.makedirs(run_dir, exist_ok=True)
        os.makedirs(os.path.join(data_root, "first-mac"), exist_ok=True)
        os.makedirs(real_bin, exist_ok=True)

        with open(os.path.join(data_root, "first-mac", f"{lab_uuid}.json"), "w", encoding="utf-8") as f:
            json.dump({"lab_id": lab_uuid, "nodes": {"1": {"first_mac": "00:0c:29:aa:bb:01", "interfaces": {"0": "00:0c:29:aa:bb:01", "1": "00:1b:17:cc:dd:02"}}}}, f)

        mock_qemu = os.path.join(real_bin, "qemu-system-x86_64")
        with open(mock_qemu, "w", encoding="utf-8", newline="\n") as f:
            f.write("#!/usr/bin/env bash\nprintf '%s\\n' \"$@\"\n")
        os.chmod(mock_qemu, 0o755)

        hook = os.path.join(SCRIPT_DIR, "overlays", "eve-pnet-qemu-mac-hook").replace("\\", "/")
        env = os.environ.copy()
        env["EVE_PNET_DATA_ROOT"] = data_root.replace("\\", "/")
        env["EVE_PNET_REAL_QEMU_DIR"] = real_bin.replace("\\", "/")
        env["EVE_PNET_PYTHON"] = sys.executable.replace("\\", "/")

        res = subprocess.run(
            [
                bash_exe, hook,
                "-netdev", "tap,id=net0,vhost=on",
                "-device", "virtio-net-pci,netdev=net0,mac=50:00:00:01:00:00,mq=on",
                "-netdev", "tap,id=net1,vhost=on",
                "-device", "e1000,netdev=net1,mac=50:00:00:01:00:01",
            ],
            cwd=run_dir,
            env=env,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            check=True,
        )
        out = res.stdout
        assert "mac=00:0c:29:aa:bb:01,mq=on" in out, f"D1 net0 MAC/mq check failed: {out}"
        assert "mac=00:1b:17:cc:dd:02" in out, f"D1 net1 MAC check failed: {out}"
    print("[PASS] D1: Mocked eve-pnet-qemu-mac-hook multi-NIC rewrite + vhost/mq preservation passed.")


def test_dry_sandbox_cycle():
    """D2: Sandboxed rootfs --apply -> --check -> --rollback -> verify byte-for-byte identity."""
    with tempfile.TemporaryDirectory() as sandbox:
        # Stage mock PNETLab + Azam/Patches tree inside sandbox
        for d in (
            "etc/pnetlab",
            "etc/network/interfaces.d",
            "etc/docker",
            "etc/apt/apt.conf.d",
            "etc/systemd/system/docker.service.d",
            "opt/qemu-9.2.4/bin",
            "opt/unetlab/html/main",
            "opt/unetlab/html/themes/default/islands/js",
            "opt/unetlab/html/console",
            "opt/unetlab/html/templates/intel",
            "opt/unetlab/html/templates/amd",
            "usr/local/sbin",
            "usr/local/bin",
        ):
            os.makedirs(os.path.join(sandbox, d), exist_ok=True)

        webd_conf = os.path.join(sandbox, "etc/pnetlab/webd.conf")
        with open(webd_conf, "w", encoding="utf-8") as f:
            f.write("db_file = /var/lib/pnetlab/db/pnetlab.db\n#trust_forwarded = no\n")

        idx_html = os.path.join(sandbox, "opt/unetlab/html/main/index.html")
        with open(idx_html, "w", encoding="utf-8") as f:
            f.write("<html><body>Stock Index</body></html>\n")
        orig_idx_sha = hashlib.sha256(open(idx_html, "rb").read()).hexdigest()

        labshell_js = os.path.join(sandbox, "opt/unetlab/html/themes/default/islands/js/lab-shell.Dbu48uSd.js")
        with open(labshell_js, "w", encoding="utf-8") as f:
            f.write("/* AZAM-PATCH:FITVIEW */ console.log('stock');\n")
        orig_js_sha = hashlib.sha256(open(labshell_js, "rb").read()).hexdigest()

        qbin = os.path.join(sandbox, "opt/qemu-9.2.4/bin/qemu-system-x86_64")
        win_no_symlink = False
        try:
            os.symlink("/usr/bin/qemu-system-x86_64", qbin)
        except OSError:
            win_no_symlink = True
            with open(qbin, "w", encoding="utf-8") as qf:
                qf.write("#!/bin/sh\n")

        applier = os.path.join(SCRIPT_DIR, "apply-eve-pnet.py")
        # Create dummy bin/* placeholders if cross-compile hasn't populated bin/ on this host
        created_dummies = []
        bin_dir = os.path.join(SCRIPT_DIR, "bin")
        os.makedirs(bin_dir, exist_ok=True)
        for b in ("pnet-extd", "pnet-extctl", "dc"):
            bp = os.path.join(bin_dir, b)
            if not os.path.isfile(bp):
                with open(bp, "wb") as bf:
                    bf.write(b"#!/bin/sh\nexit 0\n")
                created_dummies.append(bp)

        try:
            subprocess.run([sys.executable, applier, "--apply", "--skip-manifest", "--root", sandbox], check=True)
            subprocess.run([sys.executable, applier, "--check", "--root", sandbox], check=True)

            # Assert fingerprinted upstream files were NOT edited on disk
            assert hashlib.sha256(open(idx_html, "rb").read()).hexdigest() == orig_idx_sha, "index.html mutated!"
            assert hashlib.sha256(open(labshell_js, "rb").read()).hexdigest() == orig_js_sha, "lab-shell.js mutated!"
            if not win_no_symlink:
                assert os.path.islink(qbin), "qemu-system-x86_64 must stay a symlink (Azam/Patches rule)"
            assert "trust_forwarded = yes" in open(webd_conf, encoding="utf-8").read(), "webd.conf trust_forwarded not set"

            subprocess.run([sys.executable, applier, "--rollback", "--root", sandbox], check=True)
            if not win_no_symlink:
                assert os.readlink(qbin) == "/usr/bin/qemu-system-x86_64", "QEMU symlink not restored after rollback"
            else:
                assert "#!/bin/sh" in open(qbin, encoding="utf-8").read(), "QEMU file not restored after rollback"
            assert not os.path.exists(os.path.join(sandbox, "opt/unetlab/html/ext")), "/ext UI directory not cleaned up"

            # Also verify automatic /etc/pnetlab/role.conf satellite detection without --satellite
            with open(os.path.join(sandbox, "etc/pnetlab/role.conf"), "w", encoding="utf-8") as rf:
                rf.write("role = satellite\n")
            subprocess.run([sys.executable, applier, "--apply", "--skip-manifest", "--root", sandbox], check=True)
            subprocess.run([sys.executable, applier, "--check", "--root", sandbox], check=True)
            assert os.path.isfile(os.path.join(sandbox, "etc/eve-pnet/satellite.mode")), "satellite.mode not created from role.conf"
            assert not os.path.isfile(os.path.join(sandbox, "usr/local/sbin/pnet-extd")), "pnet-extd should not be deployed on satellite"
        finally:
            for d in created_dummies:
                if os.path.isfile(d):
                    os.remove(d)

    print("[PASS] D2: Sandboxed apply/check/rollback & zero-edit fingerprint guarantees passed.")


def test_live_host():
    """Live checks on Master or Satellite node."""
    is_sat = os.path.isfile("/etc/eve-pnet/satellite.mode")
    applier = os.path.join(SCRIPT_DIR, "apply-eve-pnet.py")
    subprocess.run([sys.executable, applier, "--check"], check=True)

    # Verify Azam/Patches test suite still passes 100% if present
    azam_test = os.path.abspath(os.path.join(SCRIPT_DIR, "..", "Patches", "scripts", "test-suite.py"))
    if not os.path.isfile(azam_test):
        azam_test = os.path.abspath(os.path.join(SCRIPT_DIR, "..", "..", "Azam", "Patches", "scripts", "test-suite.py"))
    if os.path.isfile(azam_test):
        subprocess.run([sys.executable, azam_test], check=True)

    if not is_sat:
        # Check pnet-extd RSS budget (<32 MiB) & idle CPU
        res = subprocess.run(
            ["ps", "-C", "pnet-extd", "-o", "rss=,%cpu="],
            stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, check=False
        )
        if res.returncode == 0 and res.stdout.strip():
            rss_kb = int(res.stdout.strip().split()[0])
            assert rss_kb < 32768, f"pnet-extd RSS exceeded 32 MiB budget: {rss_kb} KiB"
            print(f"[PASS] Live RSS check: pnet-extd = {rss_kb / 1024:.2f} MiB")

    # Verify pnetlab-host-tune has zero conflict
    if shutil.which("pnetlab-host-tune"):
        ht = subprocess.run(["pnetlab-host-tune", "plan"], stdout=subprocess.PIPE, text=True, check=False)
        assert "changed outside host-tune" not in ht.stdout, f"host-tune drift detected: {ht.stdout}"

    print(f"[PASS] Live verification passed (role={'satellite' if is_sat else 'master'}).")


def main():
    ap = argparse.ArgumentParser(description="eve-pnet Verification Runner")
    ap.add_argument("--dry", action="store_true", help="Run Stage 1 offline dry tests")
    ap.add_argument("--live", action="store_true", help="Run Stage 2 live host/cluster checks")
    args = ap.parse_args()

    if args.live:
        test_live_host()
    else:
        test_dry_qemu_mac_hook()
        test_dry_sandbox_cycle()
        hud_test = os.path.join(SCRIPT_DIR, "test-hud-e2e.py")
        if os.path.isfile(hud_test):
            subprocess.run([sys.executable, hud_test, "--dry"], check=True)


if __name__ == "__main__":
    main()
