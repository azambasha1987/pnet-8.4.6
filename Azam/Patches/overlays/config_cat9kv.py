#!/usr/bin/env python3

# scripts/config_cat9kv.py
#
# Import/Export script for Catalyst 9000v (cat9kv*) and Catalyst 9800-CL (c9800cl).
# Hardened in Azam-Patches/ to handle IOS-XE 17.x `[0] ... Enter your selection:`
# Day-0 prompts, push `startup-config` via `conf t` when no `config.iso` exists
# (c9800cl), and persist + verify NVRAM cleanly.

import getopt, importlib.util, multiprocessing, os, pexpect, re, sys, time

username = 'cisco'
password = 'cisco'
secret = 'cisco'
conntimeout = 3     # Maximum time for console connection
expctimeout = 5     # Maximum time for each short expect
longtimeout = 30    # Maximum time for each long expect
timeout = 60        # Maximum run time (conntimeout is included)

# The IOS-XE first-boot dialog will not continue without an enable secret of
# 10+ characters with upper case, lower case and a digit, and no "cisco".
# This throwaway value answers it; node_login removes it again once it reaches
# the '#' prompt, and config_put writes the target startup-config + NVRAM.
firstboot_secret = 'Pnetlab123'
# Secret older releases left on nodes exported from first boot; tried at login only.
legacy_secret = 'Eve1234567'
login_budget = 25   # Seconds node_login may spend before giving up (below the -t 45 export timeout)


def _load_vios_helpers():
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
                return mod
    return None


_VIOS_HELPERS = _load_vios_helpers()


def node_login(handler, budget=None):
    # Drive the console to a privileged '#' prompt. Every prompt the console can
    # show is handled, and the whole walk is bounded by budget.
    passwords = [password, secret, firstboot_secret, legacy_secret]
    passwords = [p for n, p in enumerate(passwords) if p not in passwords[:n]]
    set_secret = False
    prompts = [
        'Username:',                                     # 0
        'Password:',                                     # 1  line, AAA or enable password
        r'\(config',                                     # 2
        'initial configuration dialog',                  # 3  first boot
        r'terminate autoinstall\?',                      # 4
        'Enter enable secret:',                          # 5
        'Confirm enable secret:',                        # 6
        r'Enter your selection',                         # 7
        '--More--',                                      # 8
        r"Please answer 'yes' or 'no'",                  # 9
        'Press RETURN to get started',                   # 10
        '>',                                             # 11
        '#',                                             # 12
    ]
    tried = 0
    bounced = 0
    last_enable = 0
    last_no = 0
    last_sel = 0
    deadline = time.time() + (budget if budget is not None else login_budget)
    handler.sendline('\r\n')
    while time.time() < deadline:
        try:
            i = handler.expect(prompts, timeout=5)
        except pexpect.TIMEOUT:
            handler.sendline('\r\n')
            continue
        except pexpect.EOF:
            print('ERROR: console connection closed while logging in.')
            return False
        if i == 0:
            tried = 0
            handler.sendline(username)
        elif i == 1:
            if tried >= len(passwords):
                what = 'enable secret' if last_enable else 'console password'
                print('ERROR: %s not accepted (tried the lab defaults). '
                      'Remove it or set it to "%s" to export.' % (what, password))
                node_quit(handler)
                return False
            handler.sendline(passwords[tried])
            tried += 1
        elif i == 2:
            handler.sendline('end')
        elif i == 3 or i == 9:
            if time.time() - last_no < 5:
                continue
            last_no = time.time()
            handler.sendline('no')
        elif i == 4:
            handler.sendline('yes')
        elif i == 5 or i == 6:
            set_secret = True
            handler.sendline(firstboot_secret)
        elif i == 7:
            if time.time() - last_sel < 2:
                continue
            last_sel = time.time()
            handler.sendline('0')
        elif i == 8:
            handler.send('q')
            time.sleep(0.3)
            handler.send('\x15')
        elif i == 10:
            handler.sendline('\r\n')
        elif i == 11:
            if time.time() - last_enable < 3:
                continue
            if tried > 0:
                bounced += 1
                if bounced >= 2:
                    print('ERROR: enable secret not accepted (tried the lab defaults). '
                          'Remove the enable secret or set it to "%s" to export.' % secret)
                    node_quit(handler)
                    return False
            tried = 0
            last_enable = time.time()
            handler.sendline('enable')
        else:
            drain(handler)
            handler.sendline('')
            try:
                j = handler.expect([r'\(config[^\r\n]*#', r'[\r\n]?[^\r\n(]*#', r'[\r\n]?[^\r\n(]*>'],
                                   timeout=expctimeout)
            except pexpect.TIMEOUT:
                continue
            if j == 1:
                drain(handler)
                if set_secret:
                    for cmd in ['configure terminal', 'no enable secret', 'end']:
                        handler.sendline(cmd)
                        try:
                            handler.expect('#', timeout=expctimeout)
                        except pexpect.TIMEOUT:
                            pass
                    drain(handler)
                return True
            handler.sendline('end' if j == 0 else 'enable')
            if j == 2:
                last_enable = time.time()
                tried = 0
    print('ERROR: no privileged prompt on the console within %i seconds.' % int(budget if budget is not None else login_budget))
    node_quit(handler)
    return False


def drain(handler, quiet=0.5):
    while True:
        try:
            handler.read_nonblocking(65536, timeout=quiet)
        except (pexpect.TIMEOUT, pexpect.EOF):
            return


def node_quit(handler):
    if handler.isalive():
        try:
            handler.sendline('quit\n')
        except Exception:
            pass
    handler.close()


def config_get(handler):
    exec_prompt = r'[\r\n][^\r\n(]*#'
    drain(handler)

    handler.sendline('terminal length 0')
    try:
        handler.expect(exec_prompt, timeout=expctimeout)
    except Exception:
        print('ERROR: error waiting for "#" prompt.')
        node_quit(handler)
        return False

    handler.sendline('more system:running-config')
    try:
        handler.expect(r'\r?\nend\r?\n', timeout=longtimeout)
    except Exception:
        print('ERROR: running-config did not end with "end" (paging or command rejected).')
        node_quit(handler)
        return False
    raw_before = handler.before
    config = (raw_before.decode(errors='replace') if isinstance(raw_before, bytes) else str(raw_before)) + '\nend\n'
    try:
        handler.expect(exec_prompt, timeout=expctimeout)
    except Exception:
        pass

    if '% Invalid input' in config or not re.search(r'^version ', config, flags=re.M):
        print('ERROR: console output is not a running-config; not saved.')
        node_quit(handler)
        return False

    config = re.sub('\r', '', config, flags=re.DOTALL)
    config = re.sub('.*Using [0-9]+ out of [0-9]+ bytes\n', '', config, flags=re.DOTALL)
    config = re.sub('.*more system:running-config\n', '', config, flags=re.DOTALL)
    config = re.sub('!\nend.*', '!\nend\n', config, flags=re.DOTALL)
    return config


def _push_startup_config_over_serial(handler, filename):
    if not filename or not os.path.isfile(filename):
        return True
    try:
        with open(filename, 'r', encoding='utf-8', errors='replace') as fh:
            cfg_text = fh.read()
    except OSError as e:
        print(f'ERROR: cannot read {filename}: {e}')
        return False

    clean_lines = []
    for line in cfg_text.splitlines():
        st = line.strip()
        if not st or st == '!':
            continue
        if st.lower() in ('end', 'enable', 'configure terminal', 'conf t', 'write memory', 'wr'):
            continue
        clean_lines.append(line.rstrip('\r\n'))
    if not clean_lines:
        return True

    tgt_host = _VIOS_HELPERS.extract_hostname(cfg_text) if _VIOS_HELPERS else None
    if _VIOS_HELPERS is not None:
        return _VIOS_HELPERS._send_clean_lines_conf_t(
            handler, clean_lines, expctimeout, longtimeout, tgt_host=tgt_host
        )

    handler.send('configure terminal\r')
    try:
        handler.expect(r'\(config', timeout=longtimeout)
    except Exception:
        print('ERROR: failed entering configure terminal.')
        return False
    for line in clean_lines:
        handler.send(f'{line}\r')
        time.sleep(0.02)
    handler.send('end\r')
    try:
        handler.expect('#', timeout=longtimeout)
    except Exception:
        return False
    handler.send('write memory\r')
    try:
        j = handler.expect([r'\[OK\]', r'\[confirm\]', r'Overwrite'], timeout=longtimeout)
        if j in (1, 2):
            handler.send('\r')
            handler.expect(r'\[OK\]', timeout=longtimeout)
    except Exception:
        return False
    return True


def config_put(handler, filename=None):
    # Wait for IOS-XE boot + reach privileged '#' via unified login walk (handles
    # Day-0 setup dialog, `[0] Enter your selection:`, autoinstall, and WLC>/Switch>/Router>).
    boot_budget = max(longtimeout, min(240, max(60, timeout - 30)))
    if not node_login(handler, budget=boot_budget):
        print('ERROR: failed to reach privileged prompt during config_put.')
        return False

    iso_path = os.path.join(os.path.dirname(filename), 'config.iso') if filename else ''
    if iso_path and os.path.isfile(iso_path):
        # Catalyst 9000v uses prep_cat9kv*.sh -> config.iso -> bootflash:iosxe_config.txt
        handler.sendline('copy bootflash:iosxe_config.txt startup-config')
        try:
            handler.expect('Destination', timeout=longtimeout)
        except Exception:
            print('ERROR: error waiting for Confirmation prompt.')
            return False
        handler.sendline('\r')
        try:
            handler.expect('#', timeout=longtimeout)
        except Exception:
            print('ERROR: error waiting prompt # after copy.')
            return False
        handler.sendline('reload')
        try:
            k = handler.expect(['confirm', 'Save'], timeout=expctimeout)
            if k == 1:
                handler.sendline('no')
                handler.expect('confirm', timeout=longtimeout)
        except Exception:
            print('ERROR: error waiting reload confirm.')
            return False
        handler.sendline('\r')
        return True

    # Catalyst 9800-CL (no config.iso): push target startup-config over serial & persist NVRAM
    return _push_startup_config_over_serial(handler, filename)


def usage():
    print('Usage: %s <standard options>' % (sys.argv[0]))
    print('Standard Options:')
    print('-a <s>    *Action can be:')
    print('           - get: get the startup-configuration and push it to a file')
    print('           - put: put the file as startup-configuration')
    print('-f <s>    *File')
    print('-p <n>    *Console port')
    print('-t <n>     Timeout (default = %i)' % (timeout))
    print('* Mandatory option')


def now():
    return int(round(time.time() * 1000))


def main(action, filename, port):
    try:
        tmp = conntimeout
        handler = None
        while tmp > 0:
            handler = pexpect.spawn('telnet 127.0.0.1 %i' % (port))
            time.sleep(0.1)
            tmp = tmp - 0.1
            if handler.isalive():
                break

        if handler is None or not handler.isalive():
            print('ERROR: cannot connect to port "%i".' % (port))
            if handler is not None:
                node_quit(handler)
            sys.exit(1)

        if action == 'get':
            rc = node_login(handler)
            if rc is not True:
                print('ERROR: failed to login.')
                node_quit(handler)
                sys.exit(1)
            config = config_get(handler)
            if config in (False, None):
                print('ERROR: failed to retrieve config.')
                node_quit(handler)
                sys.exit(1)

            try:
                with open(filename, 'a') as fd:
                    fd.write(config)
            except Exception:
                print('ERROR: cannot write config to file.')
                node_quit(handler)
                sys.exit(1)
        elif action == 'put':
            rc = config_put(handler, filename)
            if rc is not True:
                print('ERROR: failed to push config.')
                node_quit(handler)
                sys.exit(1)

            lock = '%s/.lock' % (os.path.dirname(filename))
            if os.path.exists(lock):
                os.remove(lock)

            configured = '%s/.configured' % (os.path.dirname(filename))
            if not os.path.exists(configured):
                open(configured, 'a').close()

        node_quit(handler)
        sys.exit(0)

    except Exception as e:
        print('ERROR: got an exception')
        print(type(e))
        print(e.args)
        print(e)
        if 'handler' in locals() and handler is not None:
            node_quit(handler)
        return False


if __name__ == "__main__":
    action = None
    filename = None
    port = None

    try:
        opts, args = getopt.getopt(sys.argv[1:], 'a:p:t:f:', ['action=', 'port=', 'timeout=', 'file='])
    except getopt.GetoptError:
        usage()
        sys.exit(3)

    for o, a in opts:
        if o in ('-a', '--action'):
            action = a
        elif o in ('-f', '--file'):
            filename = a
        elif o in ('-p', '--port'):
            try:
                port = int(a)
            except Exception:
                port = -1
        elif o in ('-t', '--timeout'):
            try:
                timeout = int(a)
            except Exception:
                timeout = -1
        else:
            print('ERROR: invalid parameter.')

    if action is None or port is None or filename is None:
        usage()
        print('ERROR: missing mandatory parameters.')
        sys.exit(1)
    if action not in ['get', 'put']:
        usage()
        print('ERROR: invalid action.')
        sys.exit(1)
    if timeout < 0:
        usage()
        print('ERROR: timeout must be 0 or higher.')
        sys.exit(1)
    if port < 0:
        usage()
        print('ERROR: port must be 32768 or higher.')
        sys.exit(1)
    if action == 'get' and os.path.exists(filename):
        usage()
        print('ERROR: destination file already exists.')
        sys.exit(1)
    if action == 'put' and not os.path.exists(filename):
        usage()
        print('ERROR: source file does not already exist.')
        sys.exit(1)
    if action == 'put':
        try:
            with open(filename, 'r') as fd:
                config = fd.read()
        except Exception:
            usage()
            print('ERROR: cannot read from file.')
            sys.exit(1)

    end_before = now() + timeout * 1000
    p = multiprocessing.get_context("fork").Process(target=main, name="Main", args=(action, filename, port))
    p.start()

    while p.is_alive() and now() < end_before:
        time.sleep(1)

    if p.is_alive():
        print('ERROR: timeout occurred.')
        p.terminate()
        sys.exit(127)

    if p.exitcode != 0:
        sys.exit(127)

    sys.exit(0)
