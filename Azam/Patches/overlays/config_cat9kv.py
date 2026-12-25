#!/usr/bin/env python3

# scripts/config_csr1000v.py
#
# Import/Export script for vIOS.
#
# @author Andrea Dainese <andrea.dainese@gmail.com>
# @author Alain Degreffe <eczema@ecze.com>
# @copyright 2014-2016 Andrea Dainese
# @copyright 2017-2018 Alain Degreffe
# @license BSD-3-Clause https://github.com/dainok/unetlab/blob/master/LICENSE
# @link http://www.eve-ng.net/
# @version 20181203

import getopt, importlib.util, multiprocessing, os, pexpect, re, sys, time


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

username = 'cisco'
password = 'cisco'
secret = 'cisco'
conntimeout = 3     # Maximum time for console connection
expctimeout = 3     # Maximum time for each short expect
longtimeout = 30    # Maximum time for each long expect
timeout = 60        # Maximum run time (conntimeout is included)

# The IOS-XE first-boot dialog will not continue without an enable secret of
# 10+ characters with upper case, lower case and a digit, and no "cisco".
# This throwaway value answers it; node_login removes it again once it reaches
# the '#' prompt, and config_put's reload replaces it with the saved config.
firstboot_secret = 'Pnetlab123'
# Secret older releases left on nodes exported from first boot; tried at login only.
legacy_secret = 'Eve1234567'
login_budget = 25   # Seconds node_login may spend before giving up (below the -t 45 export timeout)

def node_login(handler):
    # Drive the console to a privileged '#' prompt. Every prompt the console can
    # show is handled, and the whole walk is bounded by login_budget: a prompt
    # with no handler used to make this loop forever until the outer -t timeout
    # killed the run, which the GUI reports as "Failed to export config (16)".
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
    deadline = time.time() + login_budget
    handler.sendline('\r\n')
    while time.time() < deadline:
        try:
            i = handler.expect(prompts, timeout = 5)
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
            # The Enter kicks repeat this question; answer it once, or a spare
            # 'no' lands in the enable secret prompt that follows.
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
            # "Go to the IOS command prompt without saving this config"
            handler.sendline('0')
        elif i == 8:
            # Quit the pager. The match may be stale (the Enter kick can scroll
            # it to the end), so Ctrl-U erases the 'q' if it lands at a prompt.
            handler.send('q')
            time.sleep(0.3)
            handler.send('\x15')
        elif i == 10:
            handler.sendline('\r\n')
        elif i == 11:
            # One Enter can echo the prompt twice; ignore repeats right after
            # an 'enable' so they are not typed into the Password: prompt.
            if time.time() - last_enable < 3:
                continue
            # Back at '>' after trying passwords: the enable secret is not one
            # we know (each 'enable' walks the whole password list).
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
            # A '#' can be stale output (an old 'C9K-1#' line echoed before the
            # console went into config mode). Accept it only once the console
            # is quiet and a fresh prompt is still privileged exec.
            drain(handler)
            handler.sendline('')
            try:
                j = handler.expect([r'\(config[^\r\n]*#', r'[\r\n][^\r\n]*#', r'[\r\n][^\r\n]*>'],
                                   timeout = expctimeout)
            except pexpect.TIMEOUT:
                continue
            if j == 1:
                drain(handler)
                if set_secret:
                    # Leave the node with no enable secret, as before first boot.
                    for cmd in ['configure terminal', 'no enable secret', 'end']:
                        handler.sendline(cmd)
                        try:
                            handler.expect('#', timeout = expctimeout)
                        except pexpect.TIMEOUT:
                            pass
                    drain(handler)
                return True
            handler.sendline('end' if j == 0 else 'enable')
            if j == 2:
                last_enable = time.time()
                tried = 0
    print('ERROR: no privileged prompt on the console within %i seconds.' % login_budget)
    node_quit(handler)
    return False

def drain(handler, quiet = 0.5, limit = 10):
    # Discard console output until it has been silent for 'quiet' seconds, or for at most
    # 'limit' seconds (a booting switch can log without pause).
    end = time.time() + limit
    while time.time() < end:
        try:
            handler.read_nonblocking(65536, timeout = quiet)
        except pexpect.TIMEOUT:
            return

def node_quit(handler):
    if handler.isalive() == True:
        handler.sendline('quit\n')
    handler.close()

def strip_preamble(config):
    # IOS XE prints its own '% ...' messages (e.g. '% Error using the collection', 0-3 times
    # per run) between the command echo and the config. Drop them, and blank lines, only
    # before the first config line: '%' lines in the body (banners) are config.
    lines = config.split('\n')
    i = 0
    while i < len(lines) and (lines[i].strip() == '' or lines[i].lstrip().startswith('%')):
        i += 1
    return '\n'.join(lines[i:])

def config_get(handler):
    # Exec prompt at the start of a line ('C9K-1#', not 'C9K-1(config)#')
    exec_prompt = r'[\r\n][^\r\n(]*#'
    drain(handler)

    # Disable paging
    handler.sendline('terminal length 0')
    try:
        handler.expect(exec_prompt, timeout = expctimeout)
    except:
        print('ERROR: error waiting for "#" prompt.')
        node_quit(handler)
        return False

    # Getting the config. Wait for its closing 'end' line rather than the first
    # '#', which can be inside the config (banners, descriptions).
    handler.sendline('more system:running-config')
    try:
        handler.expect(r'\r?\nend\r?\n', timeout = longtimeout)
    except:
        print('ERROR: running-config did not end with "end" (paging or command rejected).')
        node_quit(handler)
        return False
    config = handler.before.decode(errors = 'replace') + '\nend\n'
    try:
        handler.expect(exec_prompt, timeout = expctimeout)
    except:
        pass

    # Never save console noise over the node's startup-config.
    if '% Invalid input' in config or not re.search(r'^version ', config, flags=re.M):
        print('ERROR: console output is not a running-config; not saved.')
        node_quit(handler)
        return False

    # Manipulating the config
    config = re.sub('\r', '', config, flags=re.DOTALL)                                      # Unix style
    config = re.sub('.*Using [0-9]+ out of [0-9]+ bytes\n', '', config, flags=re.DOTALL)    # Header
    config = re.sub('.*more system:running-config\n', '', config, flags=re.DOTALL)          # Header
    config = re.sub('!\nend.*', '!\nend\n', config, flags=re.DOTALL)                        # Footer
    config = strip_preamble(config)                                                         # IOS XE '%' preamble

    return config

# Boot wait for config_put. A Cat9kv boot to its first prompt takes several minutes
# (about 6-10 under nested KVM), so the wait is long, but bounded: the old loop sent Enter
# until it saw the setup dialog and never gave up, so a node that booted without the dialog
# (IOS XE 26.2 applies iosxe_config.txt from the config CD itself) ran out execd's -t 1200.
boot_deadline = 900     # Seconds config_put waits for the first decisive console state
factory_names = ('Switch', 'Router')
# An exec prompt at the start of a line: 'Cat9k>' or 'Cat9k#', not 'rommon 1 >' or 'grub>'.
prompt_re = r'[\r\n]([A-Za-z][A-Za-z0-9._-]{0,62})([>#])(?=[ \t]*(?:[\r\n]|$))'

def saved_hostname(config):
    # The hostname the saved startup-config sets, or None.
    m = re.search(r'^hostname[ \t]+(\S+)', config or '', flags = re.M)
    return m.group(1) if m else None

def after_text(handler):
    a = handler.after
    return a.decode(errors = 'replace') if isinstance(a, bytes) else str(a)

def same_host(name, host):
    # IOS XE may shorten a long hostname in the prompt.
    return name == host or (len(name) >= 20 and host.startswith(name))

def confirm_prompt(handler, name):
    # A prompt in the boot output could be stale or part of a log line: it counts only if a
    # fresh Enter brings the same prompt back.
    drain(handler)
    handler.sendline('')
    try:
        handler.expect(r'[\r\n]' + re.escape(name) + r'[>#]', timeout = expctimeout * 2)
        return True
    except pexpect.TIMEOUT:
        return False

def apply_saved(handler, name):
    # Factory prompt (after the setup dialog, or a boot that skipped it): copy the saved
    # config the CD put on bootflash to startup-config and reload into it.
    exec_prompt = r'[\r\n]' + re.escape(name) + '#'
    drain(handler)
    handler.sendline('enable')
    try:
        i = handler.expect([exec_prompt, 'Password:'], timeout = longtimeout)
        if i == 1:
            handler.sendline(firstboot_secret)
            handler.expect(exec_prompt, timeout = longtimeout)
    except pexpect.TIMEOUT:
        print('ERROR: no "%s#" prompt after enable.' % name)
        return False
    drain(handler)
    handler.sendline('copy bootflash:iosxe_config.txt startup-config')
    while True:
        try:
            i = handler.expect(['Destination filename', r'\[confirm\]', r'%[^\r\n]*(?:Error|Invalid)[^\r\n]*',
                                exec_prompt], timeout = longtimeout)
        except pexpect.TIMEOUT:
            print('ERROR: copy bootflash:iosxe_config.txt startup-config did not finish.')
            return False
        if i == 0 or i == 1:
            handler.sendline('')
        elif i == 2:
            print('ERROR: copy to startup-config failed: %s' % after_text(handler).strip())
            return False
        else:
            break
    handler.sendline('reload')
    confirmed = False
    while True:
        try:
            i = handler.expect([r'Save\? \[yes/no\]', r'\[confirm\]'],
                               timeout = expctimeout if confirmed else longtimeout)
        except pexpect.TIMEOUT:
            if confirmed:
                return True
            print('ERROR: reload did not ask for confirmation.')
            return False
        if i == 0:
            # Saving would write the factory running-config over the copied startup-config.
            handler.sendline('no')
        else:
            handler.sendline('')
            confirmed = True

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

def config_put(handler, hostname = None, deadline = None, filename = None):
    # Wait for the boot to settle on one of:
    #  - the setup dialog: NVRAM is empty and the CD config was not applied; answer it,
    #    then copy bootflash:iosxe_config.txt to startup-config and reload.
    #  - an exec prompt: '<saved hostname>>' means IOS XE applied iosxe_config.txt from the
    #    CD at boot (26.2 does): done, nothing typed. A factory 'Switch>' with no dialog means
    #    it was not applied: copy and reload as above. With no hostname in the saved config
    #    the two look alike; a boot without the dialog had a config, so that counts as done.
    #  - a login prompt: the saved config (AAA or line login) is running: done.
    if deadline is None:
        deadline = min(boot_deadline, max(timeout - 60, 60))
    end = time.time() + deadline
    prompts = [
        'Would you like to enter the',                   # 0  setup dialog
        r'terminate autoinstall\?',                      # 1
        'Enter enable secret:',                          # 2
        'Confirm enable secret:',                        # 3
        'Enter your selection',                          # 4  setup menu after the secret
        'Press RETURN to get started',                   # 5
        'Username:',                                     # 6
        'Password:',                                     # 7
        prompt_re,                                       # 8
    ]
    dialog = False
    last_no = 0
    handler.sendline('\r\n')
    while time.time() < end:
        try:
            i = handler.expect(prompts, timeout = 5)
        except pexpect.TIMEOUT:
            handler.sendline('\r\n')
            continue
        except pexpect.EOF:
            print('ERROR: console connection closed while waiting for the boot.')
            return False
        if i == 0:
            dialog = True
            # The Enter kicks repeat this question; answer it once.
            if time.time() - last_no < 5:
                continue
            last_no = time.time()
            handler.sendline('no')
        elif i == 1:
            handler.sendline('yes')
        elif i == 2 or i == 3:
            dialog = True
            handler.sendline(firstboot_secret)
        elif i == 4:
            # "Go to the IOS command prompt without saving this config"
            handler.sendline('0')
        elif i == 5:
            handler.sendline('\r\n')
        elif i == 6 or i == 7:
            if dialog:
                print('ERROR: login prompt after the setup dialog.')
                return False
            print('Console asks for a login: the saved config is already running (applied from the config CD).')
            return True
        else:
            m = re.match(prompt_re, after_text(handler))
            name = m.group(1) if m else ''
            if name in ('grub', 'rommon') or not confirm_prompt(handler, name):
                continue
            if not dialog:
                if hostname and same_host(name, hostname):
                    print('Prompt "%s": the saved config was applied from the config CD at boot.' % name)
                    return True
                if not hostname and name in factory_names:
                    print('Prompt "%s" with no setup dialog and no hostname in the saved config: '
                          'taken as applied from the config CD.' % name)
                    return True
                if name not in factory_names:
                    print('ERROR: prompt "%s" is neither the saved hostname "%s" nor a factory prompt; '
                          'not changed.' % (name, hostname))
                    return False
                print('Factory prompt "%s" with no setup dialog: applying the saved config.' % name)
            iso_path = os.path.join(os.path.dirname(filename), 'config.iso') if filename else ''
            if not iso_path or not os.path.isfile(iso_path):
                if not node_login(handler):
                    return False
                return _push_startup_config_over_serial(handler, filename)
            return apply_saved(handler, name)
    print('ERROR: no setup dialog or exec prompt on the console within %i seconds.' % deadline)
    return False


def usage():
    print('Usage: %s <standard options>' %(sys.argv[0]));
    print('Standard Options:');
    print('-a <s>    *Action can be:')
    print('           - get: get the startup-configuration and push it to a file')
    print('           - put: put the file as startup-configuration')
    print('-f <s>    *File');
    print('-p <n>    *Console port');
    print('-t <n>     Timeout (default = %i)' %(timeout));
    print('* Mandatory option')

def now():
    # Return current UNIX time in milliseconds
    return int(round(time.time() * 1000))

# 'filename' not the 'fiename' typo: main() runs in a multiprocessing child, and since
# Python 3.14 the Linux default start method is forkserver (was fork) -> the child does
# NOT inherit globals set in __main__, so the module global 'filename' is None there.
# Use the passed-in argument instead (correct under fork/forkserver/spawn).
def main(action, filename, port):
    handler = None
    try:
        # Connect to the device
        tmp = conntimeout
        while (tmp > 0):
            handler = pexpect.spawn('telnet 127.0.0.1 %i' %(port))
            time.sleep(0.1)
            tmp = tmp - 0.1
            if handler.isalive() == True:
                break

        if (handler.isalive() != True):
            print('ERROR: cannot connect to port "%i".' %(port))
            node_quit(handler)
            sys.exit(1)

        if action == 'get':
            # Login to the device and get a privileged prompt
            #print('Try login')
            rc = node_login(handler)
            if rc != True:
                print('ERROR: failed to login.')
                node_quit(handler)
                sys.exit(1)
            config = config_get(handler)
            if config in [False, None]:
                print('ERROR: failed to retrieve config.')
                node_quit(handler)
                sys.exit(1)

            try:
                fd = open(filename, 'a')
                fd.write(config)
                fd.close()
            except:
                print('ERROR: cannot write config to file.')
                node_quit(handler)
                sys.exit(1)
        elif action == 'put':
            #print('Try login')
            try:
                with open(filename, 'r', errors = 'replace') as fd:
                    hostname = saved_hostname(fd.read())
            except OSError:
                hostname = None
            rc = config_put(handler, hostname, filename=filename)
            if rc != True:
                print('ERROR: failed to push config.')
                node_quit(handler)
                sys.exit(1)

            # Remove lock file
            lock = '%s/.lock' %(os.path.dirname(filename))

            if os.path.exists(lock):
                os.remove(lock)

            # Mark as configured
            configured = '%s/.configured' %(os.path.dirname(filename))
            if not os.path.exists(configured):
                open(configured, 'a').close()

        node_quit(handler)
        sys.exit(0)

    except Exception as e:
        print('ERROR: got an exception')
        print(type(e))  # the exception instance
        print(e.args)   # arguments stored in .args
        print(e)        # __str__ allows args to be printed directly,
        if filename:
            _lk = '%s/.lock' % (os.path.dirname(filename))
            if os.path.exists(_lk):
                try:
                    os.remove(_lk)
                except OSError:
                    pass
        if handler is not None:
            node_quit(handler)
        sys.exit(1)

if __name__ == "__main__":
    action = None
    filename = None
    port = None

    # Getting parameters from command line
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
            except:
                port = -1
        elif o in ('-t', '--timeout'):
            try:
                timeout = int(a)
            except:
                timeout = -1
        else:
            print('ERROR: invalid parameter.')

    # Checking mandatory parameters
    if action == None or port == None or filename == None:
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
            fd = open(filename, 'r')
            config = fd.read()
            fd.close()
        except:
            usage()
            print('ERROR: cannot read from file.')
            sys.exit(1)

    # Backgrounding the script
    end_before = now() + timeout * 1000
    p = multiprocessing.get_context("fork").Process(target=main, name="Main", args=(action, filename, port))
    p.start()

    while (p.is_alive() and now() < end_before):
        # Waiting for the child process to end
        time.sleep(1)

    if p.is_alive():
        # Timeout occurred
        print('ERROR: timeout occurred.')
        p.terminate()
        sys.exit(127)

    if p.exitcode != 0:
        sys.exit(127)

    sys.exit(0)
