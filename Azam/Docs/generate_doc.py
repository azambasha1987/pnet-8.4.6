import os, sys
import docx
from docx.shared import Inches, Pt, RGBColor
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.enum.table import WD_TABLE_ALIGNMENT
from docx.oxml import OxmlElement
from docx.oxml.ns import qn

def set_cell_shading(cell, color_hex):
    tcPr = cell._tc.get_or_add_tcPr()
    shd = OxmlElement('w:shd')
    shd.set(qn('w:val'), 'clear')
    shd.set(qn('w:color'), 'auto')
    shd.set(qn('w:fill'), color_hex)
    tcPr.append(shd)

def set_cell_margins(cell, top=100, bottom=100, left=150, right=150):
    tcPr = cell._tc.get_or_add_tcPr()
    tcMar = OxmlElement('w:tcMar')
    for m, val in [('top', top), ('bottom', bottom), ('left', left), ('right', right)]:
        node = OxmlElement(f'w:{m}')
        node.set(qn('w:w'), str(val))
        node.set(qn('w:type'), 'dxa')
        tcMar.append(node)
    tcPr.append(tcMar)

def set_cell_borders(cell, top=None, bottom=None, left=None, right=None):
    tcPr = cell._tc.get_or_add_tcPr()
    tcBorders = OxmlElement('w:tcBorders')
    borders = {'top': top, 'bottom': bottom, 'left': left, 'right': right}
    for b_name, b_val in borders.items():
        if b_val:
            node = OxmlElement(f'w:{b_name}')
            node.set(qn('w:val'), b_val.get('val', 'single'))
            node.set(qn('w:sz'), str(b_val.get('sz', 4)))
            node.set(qn('w:space'), '0')
            node.set(qn('w:color'), b_val.get('color', 'auto'))
            tcBorders.append(node)
        else:
            node = OxmlElement(f'w:{b_name}')
            node.set(qn('w:val'), 'none')
            tcBorders.append(node)
    tcPr.append(tcBorders)

def add_heading_1(doc, text):
    p = doc.add_paragraph()
    p.paragraph_format.space_before = Pt(16)
    p.paragraph_format.space_after = Pt(6)
    p.paragraph_format.keep_with_next = True
    r = p.add_run(text)
    r.font.name = 'Segoe UI'
    r.font.size = Pt(15)
    r.font.bold = True
    r.font.color.rgb = RGBColor(0x1B, 0x36, 0x5D)
    return p

def add_heading_2(doc, text):
    p = doc.add_paragraph()
    p.paragraph_format.space_before = Pt(12)
    p.paragraph_format.space_after = Pt(4)
    p.paragraph_format.keep_with_next = True
    r = p.add_run(text)
    r.font.name = 'Segoe UI'
    r.font.size = Pt(12.5)
    r.font.bold = True
    r.font.color.rgb = RGBColor(0x46, 0x82, 0xB4)
    return p

def add_heading_3(doc, text):
    p = doc.add_paragraph()
    p.paragraph_format.space_before = Pt(8)
    p.paragraph_format.space_after = Pt(2)
    p.paragraph_format.keep_with_next = True
    r = p.add_run(text)
    r.font.name = 'Segoe UI'
    r.font.size = Pt(10.5)
    r.font.bold = True
    r.font.color.rgb = RGBColor(0x1B, 0x36, 0x5D)
    return p

def add_paragraph(doc, text, bold_prefix=None, space_after=4):
    p = doc.add_paragraph()
    p.paragraph_format.space_before = Pt(0)
    p.paragraph_format.space_after = Pt(space_after)
    p.paragraph_format.line_spacing = 1.15
    if bold_prefix:
        r_pre = p.add_run(bold_prefix)
        r_pre.font.name = 'Segoe UI'
        r_pre.font.size = Pt(9.5)
        r_pre.font.bold = True
        r_pre.font.color.rgb = RGBColor(0x1E, 0x29, 0x3B)
    r = p.add_run(text)
    r.font.name = 'Segoe UI'
    r.font.size = Pt(9.5)
    r.font.color.rgb = RGBColor(0x33, 0x41, 0x55)
    return p

def add_bullet(doc, text, bold_prefix=None):
    p = doc.add_paragraph(style='List Bullet')
    p.paragraph_format.space_before = Pt(0)
    p.paragraph_format.space_after = Pt(2)
    p.paragraph_format.line_spacing = 1.15
    if bold_prefix:
        r_pre = p.add_run(bold_prefix)
        r_pre.font.name = 'Segoe UI'
        r_pre.font.size = Pt(9.5)
        r_pre.font.bold = True
        r_pre.font.color.rgb = RGBColor(0x1E, 0x29, 0x3B)
    r = p.add_run(text)
    r.font.name = 'Segoe UI'
    r.font.size = Pt(9.5)
    r.font.color.rgb = RGBColor(0x33, 0x41, 0x55)
    return p

def add_code_block(doc, code_text):
    tbl = doc.add_table(rows=1, cols=1)
    tbl.alignment = WD_TABLE_ALIGNMENT.CENTER
    cell = tbl.cell(0, 0)
    set_cell_shading(cell, 'F4F6F9')
    set_cell_margins(cell, top=100, bottom=100, left=150, right=150)
    set_cell_borders(cell, 
                     top={'val': 'single', 'sz': 4, 'color': 'E2E8F0'},
                     bottom={'val': 'single', 'sz': 4, 'color': 'E2E8F0'},
                     left={'val': 'single', 'sz': 16, 'color': '4682B4'},
                     right={'val': 'single', 'sz': 4, 'color': 'E2E8F0'})
    cell.width = Inches(6.5)
    p = cell.paragraphs[0]
    p.paragraph_format.space_before = Pt(0)
    p.paragraph_format.space_after = Pt(0)
    p.paragraph_format.line_spacing = 1.15
    lines = code_text.strip("\r\n").splitlines()
    for idx_l, line in enumerate(lines):
        if idx_l > 0:
            p = cell.add_paragraph()
            p.paragraph_format.space_before = Pt(0)
            p.paragraph_format.space_after = Pt(0)
            p.paragraph_format.line_spacing = 1.15
        r = p.add_run(line)
        r.font.name = 'Consolas'
        r.font.size = Pt(8.5)
        if line.strip().startswith('#'):
            r.font.color.rgb = RGBColor(0x6A, 0x99, 0x55)
        else:
            r.font.color.rgb = RGBColor(0x1E, 0x1E, 0x1E)
    p_sp = doc.add_paragraph()
    p_sp.paragraph_format.space_before = Pt(0)
    p_sp.paragraph_format.space_after = Pt(2)

def add_callout(doc, title, text, bg="EBF3FB", border_color="4682B4"):
    tbl = doc.add_table(rows=1, cols=1)
    tbl.alignment = WD_TABLE_ALIGNMENT.CENTER
    cell = tbl.cell(0, 0)
    set_cell_shading(cell, bg)
    set_cell_margins(cell, top=100, bottom=100, left=150, right=150)
    set_cell_borders(cell,
                     top={'val': 'single', 'sz': 4, 'color': 'CBD5E1'},
                     bottom={'val': 'single', 'sz': 4, 'color': 'CBD5E1'},
                     left={'val': 'single', 'sz': 24, 'color': border_color},
                     right={'val': 'single', 'sz': 4, 'color': 'CBD5E1'})
    cell.width = Inches(6.5)
    p = cell.paragraphs[0]
    p.paragraph_format.space_before = Pt(0)
    p.paragraph_format.space_after = Pt(2)
    r_title = p.add_run(title)
    r_title.font.name = 'Segoe UI'
    r_title.font.size = Pt(9.5)
    r_title.font.bold = True
    r_title.font.color.rgb = RGBColor(0x1B, 0x36, 0x5D)
    
    p2 = cell.add_paragraph()
    p2.paragraph_format.space_before = Pt(0)
    p2.paragraph_format.space_after = Pt(0)
    p2.paragraph_format.line_spacing = 1.15
    r_text = p2.add_run(text)
    r_text.font.name = 'Segoe UI'
    r_text.font.size = Pt(9.0)
    r_text.font.color.rgb = RGBColor(0x33, 0x41, 0x55)
    p_sp = doc.add_paragraph()
    p_sp.paragraph_format.space_before = Pt(0)
    p_sp.paragraph_format.space_after = Pt(2)

def add_data_table(doc, headers, rows, col_widths=None):
    tbl = doc.add_table(rows=len(rows) + 1, cols=len(headers))
    tbl.alignment = WD_TABLE_ALIGNMENT.CENTER
    
    hdr_row = tbl.rows[0]
    for idx, h_text in enumerate(headers):
        cell = hdr_row.cells[idx]
        set_cell_shading(cell, '1B365D')
        set_cell_margins(cell, top=80, bottom=80, left=100, right=100)
        set_cell_borders(cell,
                         top={'val': 'single', 'sz': 4, 'color': '1B365D'},
                         bottom={'val': 'single', 'sz': 8, 'color': '0F172A'},
                         left={'val': 'single', 'sz': 4, 'color': '334155'},
                         right={'val': 'single', 'sz': 4, 'color': '334155'})
        p = cell.paragraphs[0]
        p.paragraph_format.space_before = Pt(0)
        p.paragraph_format.space_after = Pt(0)
        r = p.add_run(h_text)
        r.font.name = 'Segoe UI'
        r.font.size = Pt(9.0)
        r.font.bold = True
        r.font.color.rgb = RGBColor(0xFF, 0xFF, 0xFF)
        
    for r_idx, row_data in enumerate(rows):
        row = tbl.rows[r_idx + 1]
        bg = 'F8F9FA' if r_idx % 2 == 1 else 'FFFFFF'
        for c_idx, cell_value in enumerate(row_data):
            cell = row.cells[c_idx]
            set_cell_shading(cell, bg)
            set_cell_margins(cell, top=70, bottom=70, left=100, right=100)
            set_cell_borders(cell,
                             top={'val': 'single', 'sz': 4, 'color': 'E2E8F0'},
                             bottom={'val': 'single', 'sz': 4, 'color': 'E2E8F0'},
                             left={'val': 'single', 'sz': 4, 'color': 'E2E8F0'},
                             right={'val': 'single', 'sz': 4, 'color': 'E2E8F0'})
            p = cell.paragraphs[0]
            p.paragraph_format.space_before = Pt(0)
            p.paragraph_format.space_after = Pt(0)
            p.paragraph_format.line_spacing = 1.15
            r = p.add_run(cell_value)
            r.font.name = 'Segoe UI'
            r.font.size = Pt(8.5)
            r.font.color.rgb = RGBColor(0x1E, 0x29, 0x3B)
            
    if col_widths:
        for row in tbl.rows:
            for idx, w in enumerate(col_widths):
                row.cells[idx].width = Inches(w)
    p_sp = doc.add_paragraph()
    p_sp.paragraph_format.space_before = Pt(0)
    p_sp.paragraph_format.space_after = Pt(2)

def build_offline_install_doc(output_path):
    doc = docx.Document()
    
    # Page setup - 1 inch margins
    for section in doc.sections:
        section.top_margin = Inches(1)
        section.bottom_margin = Inches(1)
        section.left_margin = Inches(1)
        section.right_margin = Inches(1)
        
    # Title & Metadata
    p_title = doc.add_paragraph()
    p_title.paragraph_format.space_before = Pt(0)
    p_title.paragraph_format.space_after = Pt(2)
    r_title = p_title.add_run("PNETLab 8.4.6 Multi-Node Cluster Offline Installation Guide")
    r_title.font.name = 'Segoe UI'
    r_title.font.size = Pt(18)
    r_title.font.bold = True
    r_title.font.color.rgb = RGBColor(0x1B, 0x36, 0x5D)
    
    p_sub = doc.add_paragraph()
    p_sub.paragraph_format.space_before = Pt(0)
    p_sub.paragraph_format.space_after = Pt(2)
    r_sub = p_sub.add_run("Production Operations Guide: Air-Gapped Deployment of Master Controller & Satellite Hypervisor Nodes on Ubuntu 26.04 LTS ('Resolute')")
    r_sub.font.name = 'Segoe UI'
    r_sub.font.size = Pt(10)
    r_sub.font.color.rgb = RGBColor(0x47, 0x55, 0x69)
    
    p_meta = doc.add_paragraph()
    p_meta.paragraph_format.space_before = Pt(0)
    p_meta.paragraph_format.space_after = Pt(14)
    r_meta = p_meta.add_run("Author: Azam Basha (AzamLabs) • Release: PNETLab Go Production v8.4.6 (\"Resolute\", 8.4.6resolute1) • December 2026")
    r_meta.font.name = 'Segoe UI'
    r_meta.font.size = Pt(9)
    r_meta.font.italic = True
    r_meta.font.color.rgb = RGBColor(0x64, 0x74, 0x8B)
    
    # Table of Contents
    add_heading_3(doc, "Table of Contents")
    toc_items = [
        "1. PNETLab 8.4.6 Cluster Architecture & Role Overview",
        "2. Master Node Offline Installation (Cluster Controller)",
        "3. Satellite Node Offline Installation (Compute Worker)",
        "4. Cluster Verification & Multi-Node Testing",
        "5. Post-Installation Verification & Health Checklist",
        "6. Post-Install Upgrades & Self-Healing Persistence (Solution 1)"
    ]
    for item in toc_items:
        p_toc = doc.add_paragraph(style='List Paragraph')
        p_toc.paragraph_format.space_before = Pt(0)
        p_toc.paragraph_format.space_after = Pt(1)
        r = p_toc.add_run(item)
        r.font.name = 'Segoe UI'
        r.font.size = Pt(9.5)
        r.font.color.rgb = RGBColor(0x1B, 0x36, 0x5D)
    
    doc.add_paragraph()

    # =========================================================================
    # SECTION 1
    # =========================================================================
    add_heading_1(doc, "1. PNETLab 8.4.6 Cluster Architecture & Role Overview")

    add_heading_2(doc, "1.1 Distributed Cluster Model: Master Controller vs. Satellite Worker")
    add_paragraph(doc, 
        "PNETLab v8.4.6 (\"Resolute\") features a distributed multi-node clustering engine written in Go (plus Multi-Config Sets, native pnet0 IPv6, docker_net/wg_net settings, trusted_proxies, and a 44-tool MCP server). The environment separates management and execution "
        "across two dedicated roles governed by /etc/pnetlab/role.conf ('role = master' or 'role = satellite'):")
    
    add_bullet(doc, 
        "Central management plane. Serves external Web UI, REST API, and WebSocket console traffic on TCP :443 (HTTPS/WSS) and :80 (HTTP -> HTTPS redirect) — "
        "handled directly by pnetlab-webd.socket in Pure Go TLS mode on fresh installs, or by Apache reverse-proxying to internal loopback listeners 127.0.0.1:8029 (HTTP backend) and 127.0.0.1:8024 (console/labstate) on upgraded hosts. "
        "Also hosts the SQLite database (/var/lib/pnetlab/db/pnetlab.db), Guacamole daemon (guacd), cluster deb staging (/opt/unetlab/data/satellite), PSK/SSH keys (/etc/pnetlab/cluster/), and node placement scheduler.",
        bold_prefix="• Master Node (Controller): ")
    
    add_bullet(doc, 
        "Dedicated virtualization worker. Runs pnetlab-execd listening on cluster RPC port TCP 9050 to execute QEMU, Cisco IOL, and Docker lab nodes. "
        "Satellites run pnetlab-webd in health-routes-only mode (no web UI, no local login, no standalone application database); jobs and consoles are dispatched and proxied by the Master over TCP 9050, "
        "authenticated via HMAC-SHA256 with Ed25519 TLS certificates (/etc/pnetlab-satellite/), and synchronized from the Master via restricted SSH rrsync.",
        bold_prefix="• Satellite Nodes 1..5 (Compute Workers): ")

    add_code_block(doc, 
"""+---------------------------------------------------------------------------------------+
|                                MASTER NODE (Controller)                               |
|  IP: 192.168.1.23 (Example) • Role: role = master (/etc/pnetlab/role.conf)           |
|  • External Web/WSS (:443/:80)           • Loopback Internal (:8024 console / :8029)  |
|  • Pure Go TLS or Apache Reverse Proxy   • Local SQLite DB (/var/lib/pnetlab/db/)     |
|  • Cluster Manager & PSK (/etc/pnetlab/cluster/) • Deb Staging (/opt/unetlab/data/sat)|
+-------------------------------------------+-------------------------------------------+
                                            |
               +----------------------------+---------------------------+
               | HTTPS Join (:443)          | Cluster RPC (:9050)       | SSH rsync (:22)
               | /cluster/api.php?action=join| Exec, State & Console Mux | (rrsync /opt/unetlab)
               v                            v                           v
+---------------------------------------------------------------------------------------+
|                       SATELLITE NODE 1..5 (Compute Hypervisor)                        |
|  IP: 192.168.1.18 (Example) • Role: role = satellite (/etc/pnetlab/role.conf)        |
|  • pnetlab-execd (:9050 cluster listener) • RPC State Dispatch (/run/pnetlab/)        |
|  • pnetlab-webd (Health routes only)     • Ed25519 TLS Cert (/etc/pnetlab-satellite/) |
|  • QEMU, IOL, Docker node execution      • Optional tmpfs (NODE_TMPFS=1 & RAM > 16GB) |
|  • Authorized rrsync key from Master     • No local web UI / No standalone SQLite DB  |
+---------------------------------------------------------------------------------------+""")

    add_heading_2(doc, "1.2 Cluster Interconnect Requirements & Network Port Matrix")
    add_paragraph(doc, 
        "For seamless cluster communication, the following network ports must be open and reachable between clients, the Master, and all Satellite nodes:")
    
    port_headers = ["Protocol / Port", "Source Host", "Destination Host", "Purpose & Service"]
    port_rows = [
        ["TCP 443 / 80 (HTTPS/WSS)", "Client Browser & Satellite", "Master Node", "Web UI, REST API, and WSS console/labstate proxy; Satellite join handshake (/cluster/api.php?action=join). Port 80 redirects to 443."],
        ["TCP 9050 (Cluster RPC)", "Master Node", "Satellite Node", "Cluster RPC execution, telemetry, and proxied console listener managed by pnetlab-execd on Satellite"],
        ["TCP 22 (SSH/rrsync)", "Master Node", "Satellite Node", "Synchronization of images, icons, templates, and cluster deb pushes (SSH key restricted via rrsync to /opt/unetlab)"],
        ["UDP 51820 (WireGuard, optional)", "Master Node", "Satellite Node", "Optional encrypted Secure tunnel for satellite lab links and browser consoles (wg_net in 8.4.6)"],
        ["127.0.0.1:8024 / :8029 (:8443/:8080)", "Local Host Only", "Local Host Only", "Loopback-only pnetlab-webd console/labstate (:8024) and internal HTTP backend (:8029; or 127.0.0.1:8443/8080 override when eve-pnet pnet-extd owns :443/:80); NEVER exposed on LAN"]
    ]
    add_data_table(doc, port_headers, port_rows, col_widths=[1.5, 1.2, 1.2, 2.6])

    # =========================================================================
    # SECTION 2
    # =========================================================================
    add_heading_1(doc, "2. Master Node Offline Installation (Cluster Controller)")
    add_paragraph(doc, 
        "The Master Node acts as the central cluster manager, hosting the SQLite database, web/console services, and cluster controller endpoints. "
        "Every PNetLab-specific artifact (pnetlab-go, pnetlab-go-docker, libssl1.1, lib32gcc1, guacd, OCI node images, and Azam/{Patches,Customization,eve-pnet}) "
        "installs locally from disk without PNetLab cloud servers. On a fresh bare Ubuntu 26.04 host, standard Ubuntu and Docker CE APT repositories "
        "(or a local offline APT cache/mirror) are still required during Steps 4 and 6 for base OS libraries and docker-ce.")

    add_heading_2(doc, "Step 1: Stage pnet-8.4.6 on Master Server")
    add_paragraph(doc, "Place the complete pnet-8.4.6 bundle directory (including pnetlab-debs/, deps/, guac/, oci-images*, and Azam/) at /opt/pnet-8.4.6:")
    add_code_block(doc, 
"""# Clone the complete offline bundle repository (includes pnetlab-debs/, deps/, guac/, and Azam/):
git clone https://github.com/azambasha1987/pnet-8.4.6.git /opt/pnet-8.4.6

# Or if transferring an archive via SCP/USB, extract into /opt/pnet-8.4.6 and cd into it:
cd /opt/pnet-8.4.6""")

    add_heading_2(doc, "Step 2: Enforce Permissions & Sanitize Line Endings")
    add_paragraph(doc, "Sanitize any Windows CRLF line endings and enforce executable permissions across all shell/Python scripts and helpers:")
    add_code_block(doc, 
r"""cd /opt/pnet-8.4.6
find . -maxdepth 5 -type f \( -name '*.sh' -o -name '*.py' -o -name 'pnet-qemu-wrapper' -o -name 'pnet-docker-wrapper' -o -name 'pnet-nsenter-wrapper' -o -name 'pnet-rrsync' -o -name 'pnet-azam-selfheal' -o -name 'eve-pnet-selfheal' -o -name 'eve-pnet-qemu-mac-hook' \) -exec sed -i 's/\r$//' {} +
find . -maxdepth 5 -type f \( -name '*.sh' -o -name '*.py' -o -name 'pnet-qemu-wrapper' -o -name 'pnet-docker-wrapper' -o -name 'pnet-nsenter-wrapper' -o -name 'pnet-rrsync' -o -name 'pnet-azam-selfheal' -o -name 'eve-pnet-selfheal' -o -name 'eve-pnet-qemu-mac-hook' \) -exec chmod +x {} +""")

    add_heading_2(doc, "Step 3: Run the Master Production Installer")
    add_paragraph(doc, "Execute the production installation script on the Master host (reboots automatically on completion; supported flags: --no-reboot, --unsigned-dev-bundle, --force-reinstall):")
    add_code_block(doc, "sudo bash install-pnetlab-8.4.6-resolute.sh")
    add_callout(doc, "[AUTOMATED] Pre-Verify Patches + Post-Verify Skins & eve-pnet Pipeline (Azam/)",
        "Right before Step 14 (\"Checking the engine database...\"), the installer triggers Azam/Patches/apply-fixes.sh "
        "(invoking apply-fixes.py and apply-optimizations.sh). After all upstream verification checks pass (keeping webd_holds_web_ports intact), "
        "it runs Azam/Customization/scripts/install-azam-skins.py --apply (staging /usr/local/lib/pnet-azam-customization/ and preserving stock themes by default unless --default-skin is passed) "
        "and Azam/eve-pnet/apply-eve-pnet.sh (deploying pnet-extd on :443/:80 with /etc/pnetlab/role.conf auto-detection and APT self-healing). "
        "Azam/Patches also stages /usr/local/lib/pnet-azam-patches/, /usr/local/sbin/pnet-azam-selfheal (flock-serialized + stale backup purging on package upgrades), "
        "/etc/apt/apt.conf.d/99-pnetlab-azam-patches (DPkg::Post-Invoke), and pnet-azam-postupgrade.path watching pnetlab-go*.list, lvm2*.list, apport.list, and qemu-system-x86*.list. "
        "Key fixes include Pure Go TLS/proxy reconciliation, ELF .gopclntab export limit & internal/labname path validator patching (dots, spaces, '&', symbols), "
        "rebased 8.4.6 config_*.py overlays, zz-pnetlab-qemu.conf sysctl precedence, pnet-post-ovfstartup.sh KVM halt_poll_ns=0 tuning, 80-ifupdown.rules dracut/initramfs cleanup, "
        "SQLite WAL ownership, 5-minute pnet-lab-sanitizer.timer & 2-minute pnet-sat-orphan-cleanup.timer, cache=none nxosv9k RAM optimization & pnet-qemu-wrapper, "
        "ZRAM zstd, THP=never, pnet-ksm-burst (10000/10ms -> 2000/20ms preserving 8.4.x swappiness=10), universal UI panel fixes, and symmetric Fit View centering (?v=azam-<sha8>).")
    add_paragraph(doc, "The installer executes sequentially across 14 numbered steps ([1/14] through [14/14]) with a progress UI and full logging to /var/log/install-pnetlab-resolute.log:")

    phase_headers = ["Installer Steps", "Stage Title", "Key Operations"]
    phase_rows = [
        ["[1/14] – [3/14]", "Preflight & Repo Prep", "Cleans stale dpkg locks, sets root password, refreshes APT metadata, and removes conflicting distro docker.io / containerd / runc."],
        ["[4/14] – [6/14]", "OS Libs, Compat & Docker", "Installs base Ubuntu libs + qemu-system-x86, side-loads libssl1.1 + lib32gcc1 dummy, and installs Docker CE ('resolute')."],
        ["[7/14] – [9/14]", "PNetLab Deps, QEMU & guacd", "Installs local pnetlab-go & pnetlab-go-docker packages, floors kernel + runs pnetlab-host-tune, wires /opt/qemu -> stock QEMU, verifies guacd."],
        ["[10/14]", "Container & Config Content", "Loads bundled OCI/Docker node images and merges bundle config_scripts into /opt/unetlab/config_scripts."],
        ["[11/14] – [12/14]", "Web Ingress & Least Privilege", "Configures pnetlab-webd (:443/:80; loopback 127.0.0.1:8024/:8029), pnet-shell-lane.socket, GUAC_CRYPT_KEY, AI/MCP (44 tools), and retires legacy www-data sudoers grant."],
        ["[13/14] – [14/14]", "Hardening, Verification & Add-ons", "Applies permissions/ifupdown/ovfstartup setup, runs Azam/Patches pre-verification, passes upstream Verification, applies Azam/Customization skins + Azam/eve-pnet, and reboots."]
    ]
    add_data_table(doc, phase_headers, phase_rows, col_widths=[1.2, 1.7, 3.6])

    add_heading_2(doc, "Step 4: Automated Reboot & Web Console Access")
    add_paragraph(doc, "Upon completion, the installer reboots the server to bind the Linux kernel, net.ifnames=0 (eth0), and pnet0 bridge. Log in to the web interface:")
    
    access_headers = ["Parameter", "Access Details"]
    access_rows = [
        ["Web Interface URL", "https://<master-ip>/  (e.g., https://192.168.1.23/)"],
        ["Default Username", "admin"],
        ["Default Password", "pnet"]
    ]
    add_data_table(doc, access_headers, access_rows, col_widths=[2.2, 4.3])

    add_heading_2(doc, "Step 5: Configure Cluster Controller & Generate Cluster PSK")
    add_paragraph(doc, "To allow Satellite nodes to authenticate and join, generate a Cluster Pre-Shared Key (PSK) on the Master:")
    add_bullet(doc, "Log into the Master web interface: https://<master-ip>/ (admin / pnet).")
    add_bullet(doc, "Navigate to: Clusters in the left Admin navigation sidebar.")
    add_bullet(doc, "In the Cluster card, click 'Generate' (or 'Regenerate' if replacing an existing key) and confirm to generate a 64-character hexadecimal Cluster pre-shared key.")
    add_bullet(doc, "Copy and securely record the Master IP and 64-hex PSK for offline/CLI Satellite join (alternatively, use 'Add satellite' in the same view if Master can reach the Satellite over SSH).")
    add_bullet(doc, "You can also retrieve the active cluster PSK directly on the Master CLI: sudo cat /etc/pnetlab/cluster/psk.")

    add_heading_2(doc, "Step 6: Verify Satellite Deb Cache & SQLite Database")
    add_paragraph(doc, 
        "Verify that the installer has staged the Debian packages under /opt/unetlab/data/satellite/ "
        "and certified the local SQLite database engine:")
    add_code_block(doc, 
r"""# Verify staged deb packages in satellite directory
ls -lh /opt/unetlab/data/satellite/
# Expected: pnetlab-go_*.deb and pnetlab-go-docker_*.deb

# Verify engine database integrity (SQLite)
sudo /usr/sbin/pnetlab-ctl db check -file /var/lib/pnetlab/db/pnetlab.db
# Expected: /var/lib/pnetlab/db/pnetlab.db: integrity ok, schema version 3""")

    add_heading_2(doc, "Step 7: Upload Appliance Images & Fix Permissions")
    add_paragraph(doc, "Upload your network appliance disk images to /opt/unetlab/addons/ and run the permissions fixer:")
    add_code_block(doc, "sudo /opt/unetlab/wrappers/unl_wrapper -a fixpermissions")

    # =========================================================================
    # SECTION 3
    # =========================================================================
    add_heading_1(doc, "3. Satellite Node Offline Installation (Compute Worker)")
    add_paragraph(doc, 
        "Satellite nodes provide horizontal compute expansion. They execute virtual machines and container nodes while offloading "
        "CPU and RAM from the Master controller.")

    add_heading_2(doc, "Step 1: Stage pnet-8.4.6 on Satellite Server")
    add_paragraph(doc, "Copy the pnet-8.4.6 bundle directory to /opt/pnet-8.4.6 on the Satellite host (via SCP/USB or git clone; stage via /tmp first if using a non-root SSH user):")
    add_code_block(doc, 
"""# Example SCP from Master to a non-root user on Satellite:
# scp -r /opt/pnet-8.4.6 user@<satellite-ip>:/tmp/pnet-8.4.6

# On Satellite: Move bundle into /opt/pnet-8.4.6 as root
sudo mv /tmp/pnet-8.4.6 /opt/pnet-8.4.6
cd /opt/pnet-8.4.6""")

    add_heading_2(doc, "Step 2: Enforce Permissions & Sanitize Line Endings")
    add_code_block(doc, 
r"""cd /opt/pnet-8.4.6
find . -maxdepth 5 -type f \( -name '*.sh' -o -name '*.py' -o -name 'pnet-qemu-wrapper' -o -name 'pnet-docker-wrapper' -o -name 'pnet-nsenter-wrapper' -o -name 'pnet-rrsync' -o -name 'pnet-azam-selfheal' -o -name 'eve-pnet-selfheal' -o -name 'eve-pnet-qemu-mac-hook' \) -exec sed -i 's/\r$//' {} +
find . -maxdepth 5 -type f \( -name '*.sh' -o -name '*.py' -o -name 'pnet-qemu-wrapper' -o -name 'pnet-docker-wrapper' -o -name 'pnet-nsenter-wrapper' -o -name 'pnet-rrsync' -o -name 'pnet-azam-selfheal' -o -name 'eve-pnet-selfheal' -o -name 'eve-pnet-qemu-mac-hook' \) -exec chmod +x {} +""")

    add_heading_2(doc, "Step 3: Run Satellite Production Installer (--no-reboot)")
    add_paragraph(doc, 
        "Launch the installer on the Satellite using the --no-reboot flag. This installs the required virtualization packages, "
        "QEMU wiring, Docker CE, and pnetlab-go daemons while allowing you to join the cluster immediately before the first boot:")
    add_code_block(doc, "sudo bash install-pnetlab-8.4.6-resolute.sh --no-reboot")
    add_callout(doc, "[NOTE] Satellite Role & Auto-Reconciliation", 
                "The installer stages the base packages initially as 'master'. Upon running pnet-satellite-join in Step 4, "
                "/etc/pnetlab/role.conf switches to 'role = satellite', pnet-azam-selfheal --force and eve-pnet-selfheal run automatically, "
                "pnet-extd is stopped/disabled so pnetlab-webd serves health routes only, and pnetlab-execd opens cluster RPC (:9050).")

    add_heading_2(doc, "Step 4: Execute Cluster Join (pnet-satellite-join)")
    add_paragraph(doc, 
        "Execute the cluster join utility as root, supplying the Master IP, a unique Satellite slot ID (1 to 5), "
        "a display name, the 64-hex PSK from the Master, and optionally --ip (auto-detected toward the Master if omitted):")
    add_code_block(doc, 
"""# Syntax:
# sudo /opt/unetlab/scripts/pnet-satellite-join --master <MASTER_IP> --id <1..5> --name "<DISPLAY_NAME>" --psk <64_HEX_PSK> [--ip <SATELLITE_IP>]

# Optional convenience symlink in PATH:
sudo ln -sf /opt/unetlab/scripts/pnet-satellite-join /usr/local/sbin/pnet-satellite-join

# Example Command:
sudo /opt/unetlab/scripts/pnet-satellite-join --master 192.168.1.23 --id 1 --name "Satellite-01" \\
  --psk <64_HEX_PSK> \\
  --ip 192.168.1.18""")

    add_paragraph(doc, "What pnet-satellite-join Does Automatically:", bold_prefix="Automated Operations: ")
    add_bullet(doc, "Generates an Ed25519 TLS keypair (/etc/pnetlab-satellite/satd-cert.pem and satd-key.pem).", bold_prefix="1. TLS Identity: ")
    add_bullet(doc, "Computes an HMAC-SHA256 signature using the 64-hex PSK over a JSON payload with a timestamp (verified within ±300s).", bold_prefix="2. Cryptographic Handshake: ")
    add_bullet(doc, "Sends an authenticated POST to https://<master>/cluster/api.php?action=join.", bold_prefix="3. Master Validation: ")
    add_bullet(doc, "Writes cluster peer configuration to /etc/pnetlab-satellite/satd.conf (permissions 0600: master_ip, host_id, name, psk).", bold_prefix="4. Peer Configuration: ")
    add_bullet(doc, "Writes /etc/pnetlab/role.conf with 'role = satellite'.", bold_prefix="5. Role Assignment: ")
    add_bullet(doc, "Pins the Master's rsync public key in /root/.ssh/authorized_keys jailed to command=\"/usr/bin/rrsync /opt/unetlab\",restrict.", bold_prefix="6. Secure Sync Jail: ")
    add_bullet(doc, "Runs pnetlab-host-tune plan/apply, restarts pnetlab-execd (opens cluster RPC port :9050), and restarts pnetlab-webd (health-routes-only mode).", bold_prefix="7. Host Tuning & Service Transition: ")

    add_heading_2(doc, "Step 5: Synchronize Appliance Disk Images")
    add_paragraph(doc, 
        "Appliance disk images must exist on the Satellite node under /opt/unetlab/addons/ to boot nodes locally. "
        "Cluster sync pushes images automatically over rrsync, or you can pre-seed /opt/unetlab/addons/ manually from the Master:")
    add_code_block(doc, 
"""# On Master Node: Sync all QEMU, IOL, Dynamips, and Docker images to Satellite
rsync -avz --progress /opt/unetlab/addons/ root@<satellite-ip>:/opt/unetlab/addons/

# On Satellite Node: Always fix permissions after receiving new images
sudo /opt/unetlab/wrappers/unl_wrapper -a fixpermissions""")

    add_heading_2(doc, "Step 6: Reboot Satellite & Activate Hypervisor")
    add_paragraph(doc, "Reboot the Satellite host to activate the Linux kernel, net.ifnames=0, and bridge bindings:")
    add_code_block(doc, "sudo reboot")

    # =========================================================================
    # SECTION 4
    # =========================================================================
    add_heading_1(doc, "4. Cluster Verification & Multi-Node Testing")
    add_paragraph(doc, 
        "Once both Master and Satellite nodes have rebooted, verify cluster connectivity and execute an end-to-end multi-node lab test.")

    add_heading_2(doc, "4.1 Master GUI Cluster Health Check")
    add_bullet(doc, "Log into the Master web interface: https://<master-ip>/ (admin / pnet).")
    add_bullet(doc, "Navigate to: Clusters in the left Admin navigation sidebar.")
    add_bullet(doc, "Verify Satellite Status: The satellite node (e.g. 'Satellite-01') should show an active/online status indicator.")
    add_bullet(doc, "Check Telemetry: Live CPU utilization, memory allocation, and disk metrics from the Satellite should display on the Master dashboard.")

    add_heading_2(doc, "4.2 Satellite Listener & Runtime Verification")
    add_paragraph(doc, "Log into the Satellite node terminal and verify the following runtime indicators:")
    add_code_block(doc, 
"""# 1. Verify Satellite Role is active
cat /etc/pnetlab/role.conf
# Expected Output: role = satellite

# 2. Verify pnetlab-execd cluster listener is open on port 9050
ss -ltn | grep 9050
# Expected Output: LISTEN 0 ... *:9050

# 3. Verify Satellite Cluster Configuration is populated (mode 0600, root-only)
sudo cat /etc/pnetlab-satellite/satd.conf
# Expected Output: JSON with master_ip, host_id, name, and psk
# (Note: /etc/pnetlab/cluster-db.conf only exists on hosts originally joined under pre-8.3 releases.)

# 4. Inspect node tmp storage (tmpfs when NODE_TMPFS=1 in /etc/default/pnetlab-tmpfs & RAM > 16 GiB)
df -h /opt/unetlab/tmp
# Expected Output: tmpfs (~25% RAM) if tmpfs is enabled; otherwise rootfs ext4 partition""")

    add_heading_2(doc, "4.3 Distributed Multi-Hypervisor Lab Validation")
    add_paragraph(doc, "Create a test lab in the PNetLab Web UI to confirm multi-node execution:")
    add_bullet(doc, "Create a new lab named 'Cluster-Verification-Lab'.")
    add_bullet(doc, "Add Router-01: Set 'Server' placement to 'Master'.")
    add_bullet(doc, "Add Router-02: Set 'Server' placement to your Satellite node (e.g. 'Satellite-01').")
    add_bullet(doc, "Connect Router-01 (e0/0) to Router-02 (e0/0) via a point-to-point link.")
    add_bullet(doc, "Start both routers: Confirm both transition to running (blue LEDs).")
    add_bullet(doc, "Open consoles and configure IP addresses (e.g., 10.1.1.1/24 on Router-01, 10.1.1.2/24 on Router-02).")
    add_bullet(doc, "Execute ping: Confirm 100% bidirectional ICMP reachability across the inter-hypervisor bridge.")

    # =========================================================================
    # SECTION 5
    # =========================================================================
    add_heading_1(doc, "5. Post-Installation Verification & Operational Health Checklist")
    add_paragraph(doc, 
        "Use this comprehensive health checklist to certify that all core daemons, network interfaces, and database subsystems are operating nominally:")

    add_heading_2(doc, "5.1 Master Node Health Verification")
    add_code_block(doc, 
r"""# 1. Master platform doctor check (requires sudo to read DB/conf; certifies 26 Master checks)
sudo /usr/sbin/pnetlab-webd doctor
# Expected Output: === overall: ok === (26/26 OK lines)

# 2. Verify core PNetLab daemons are active
systemctl status pnetlab-webd.service --no-pager
systemctl status pnetlab-execd.service --no-pager

# 3. Verify external web ingress and internal loopback console listeners
ss -ltn | grep -E ':(80|443|8024|8029)\b'
# Expected: External *:80 and *:443 (Pure Go pnetlab-webd.socket or Apache),
#           plus internal loopback 127.0.0.1:8024 (and 127.0.0.1:8029 on Apache-fronted hosts)

# 4. Verify SQLite database integrity (requires sudo / www-data read access)
sudo /usr/sbin/pnetlab-ctl db check -file /var/lib/pnetlab/db/pnetlab.db
# Expected: /var/lib/pnetlab/db/pnetlab.db: integrity ok, schema version 3

# 5. Verify network bridge
ip addr show pnet0
# Expected: pnet0 active with valid IP address""")

    add_heading_2(doc, "5.2 Satellite Node Health Verification")
    add_code_block(doc, 
r"""# 1. Satellite platform doctor check
sudo /usr/sbin/pnetlab-webd doctor
# Expected Output: === overall: ok === (25 OK + 1 skipped: satellite host on database)

# 2. Verify satellite executor daemon is active
systemctl status pnetlab-execd.service --no-pager

# 3. Verify cluster RPC listener
ss -ltn | grep 9050
# Expected: LISTEN 0 ... *:9050

# 4. Verify TLS certificate presence (requires sudo because /etc/pnetlab-satellite is 0700)
sudo ls -la /etc/pnetlab-satellite/satd-cert.pem /etc/pnetlab-satellite/satd-key.pem

# 5. Verify node tmpfs mount (active when NODE_TMPFS=1 in /etc/default/pnetlab-tmpfs & RAM > 16 GiB)
mount | grep /opt/unetlab/tmp
# Expected: tmpfs on /opt/unetlab/tmp type tmpfs (when enabled); otherwise rootfs ext4""")

    add_heading_2(doc, "5.3 Package & Web Payload Integrity Verification")
    add_code_block(doc, 
"""# 1. Verify installed status of core PNetLab Debian packages
dpkg -l pnetlab-go pnetlab-go-docker
# Expected: Packages show 'hi' or 'ii' status (held/install ok installed)

# 2. Verify /opt/unetlab/html web payload ownership
ls -ld /opt/unetlab/html
# Expected: drwxr-xr-x ... www-data www-data /opt/unetlab/html

# 3. Verify Guacamole proxy daemon and host-shell socket are active
systemctl status guacd --no-pager
systemctl status pnet-shell-lane.socket --no-pager

# 4. Verify path validator, ELF export limit & SQLite WAL pool checks
sudo python3 /opt/pnet-8.4.6/Azam/Patches/scripts/patch-path-validator.py --check
# Expected: Exit status 0 and all 5 validators report [UPSTREAM RESOLVED] ... Already Patched
sudo python3 /opt/pnet-8.4.6/Azam/Patches/scripts/patch-export-limits.py --check
# Expected: [UPSTREAM RESOLVED] No legacy 10,000-item / 1 GiB archive cap
sudo python3 /opt/pnet-8.4.6/Azam/Patches/scripts/patch-webd-sqlite.py --check
# Expected: [UPSTREAM RESOLVED] pnetlab-webd: store.Open SetMaxOpenConns(1) active

# 5. Verify 36-point hypervisor, UI/observability & Solution 1 self-healing test suite
sudo python3 -B /opt/pnet-8.4.6/Azam/Patches/scripts/test-suite.py
# Expected: RESULTS: 36/36 Optimizations Verified. 0 Failures.

# 6. Verify host-tune, Solution 1 patches, Studio skins & eve-pnet extensions
sudo pnetlab-host-tune plan
# Expected: host-tune: nothing to do
sudo bash /usr/local/lib/pnet-azam-patches/apply-fixes.sh --check
# Expected: Exit status 0 (all bundle, binary, OS, and self-healing checks active)
sudo python3 /usr/local/lib/pnet-azam-customization/scripts/install-azam-skins.py --check
# Expected: [CHECK OK] Azam/Customization Studio skins verified.
sudo python3 /usr/local/lib/eve-pnet/apply-eve-pnet.py --check
# Expected: [CHECK OK] eve-pnet installation verified with zero drift.
systemctl is-active pnet-azam-postupgrade.path pnet-extd.service
# Expected: active (master) / pnet-extd inactive or omitted on satellite""")

    # =========================================================================
    # SECTION 6
    # =========================================================================
    add_heading_1(doc, "6. Post-Install Upgrades & Self-Healing Persistence (Solution 1)")
    add_paragraph(doc,
        "Whenever a future upstream release or offline bundle arrives, PNETLab 8.4.6 preserves all Azam/Patches, Azam/Customization, and Azam/eve-pnet layers "
        "using two layers: pre-install bundle reconciliation and persistent post-upgrade host self-healing:")

    add_heading_2(doc, "6.1 Upgrading via pnetlab-update or Offline Bundle")
    add_bullet(doc, "Apply official 8.4.x patch releases with sudo pnetlab-update apply --unsigned=<sha256> <pnetlab-patch.tgz> on the Master, then run Sync Satellite in System -> Clusters.", bold_prefix="• In-Place Patcher: ")
    add_bullet(doc, "Even if an upgrade occurs out-of-band via apt upgrade, raw dpkg -i, pnetlab-update, or a Master -> Satellite .deb push, Solution 1 automatically heals the host without manual steps.", bold_prefix="• Automatic Host Self-Healing: ")

    add_heading_2(doc, "6.2 Solution 1 Components & Verification")
    add_bullet(doc, "Staging bundles at /usr/local/lib/pnet-azam-patches/ (dispatcher /usr/local/sbin/pnet-azam-selfheal), /usr/local/lib/pnet-azam-customization/, and /usr/local/lib/eve-pnet/ (/usr/local/sbin/eve-pnet-selfheal).", bold_prefix="1. Dispatchers & Stages: ")
    add_bullet(doc, "Triggers via /etc/apt/apt.conf.d/99-pnetlab-azam-patches, 99-azam-customization-skins, 99-eve-pnet-patches (DPkg::Post-Invoke) and pnet-azam-postupgrade.path (watching pnetlab-go*.list, lvm2*.list, apport.list, qemu-system-x86*.list) / eve-pnet-postupgrade.path (watching pnetlab-go*.list).", bold_prefix="2. APT + Systemd Triggers: ")
    add_bullet(doc, "When pnetlab-go changes version, stale .orig / .backup-* files are purged automatically before re-applying binary/UI patches, Studio skins (preserving /etc/pnetlab/azam-skin.conf), and role-aware eve-pnet overlays (detecting /etc/pnetlab/role.conf).", bold_prefix="3. Version-Safe Rollback Hygiene: ")
    add_code_block(doc,
r"""# Inspect Solution 1 self-healing state and recent runs
cat /var/lib/pnet-azam-patches/applied.state
sudo tail -n 30 /var/log/pnet-azam-selfheal.log

# Force a manual check / repair at any time
sudo /usr/local/sbin/pnet-azam-selfheal --force
sudo bash /usr/local/lib/pnet-azam-patches/apply-fixes.sh --check
sudo python3 /usr/local/lib/pnet-azam-customization/scripts/install-azam-skins.py --check
sudo python3 /usr/local/lib/eve-pnet/apply-eve-pnet.py --check""")

    add_callout(doc, "[SUMMARY] Installation Complete & Production Ready", 
                "With this multi-node cluster architecture established, your Master controller orchestrates lab sessions securely, "
                "Satellites execute virtual routers cleanly, and Solution 1 keeps all nodes self-healed across upgrades.")
    
    doc.save(output_path)
    print(f"Successfully generated clean Offline Install document at: {output_path}")

if __name__ == '__main__':
    target = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'Offline Install.docx')
    build_offline_install_doc(target)
