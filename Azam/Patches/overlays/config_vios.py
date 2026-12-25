#!/usr/bin/env python3

# scripts/config_vios.py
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
    """Load shared IOSv/IOSvL2 normalization & CVAC helpers cleanly without duplication."""
    here = os.path.dirname(os.path.abspath(__file__))
    for cand in (
        "/usr/local/bin/pnet-vios-config-normalize.py",
        os.path.join(os.path.dirname(here), "scripts", "vios_config_normalizer.py"),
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
expctimeout = 10    # Maximum time for each short expect (3 was too short: a
                    # vIOS still settling right after boot, or a console under
                    # load, would miss the prompt -> "error waiting for ..." ->
                    # export fails with a red toast. The overall -t timeout
                    # (default 45-60s) still bounds the whole run.)
longtimeout = 30    # Maximum time for each long expect
timeout = 60        # Maximum run time (conntimeout is included)

def node_login(handler):
    # Send an empty line, and wait for the login prompt
    i = -1
    while i == -1:
        try:
            handler.send('\r')
            i = handler.expect([
                'Username:',
                r'\(config',
                '>',
                '#',
                'Would you like to enter the'], timeout = 5)
        except pexpect.EOF:
            return False
        except Exception:
            if not handler.isalive():
                return False
            i = -1
            time.sleep(0.2)

    if i == 0:
        # Need to send username and password
        handler.sendline(username)
        try:
            handler.expect('Password:', timeout = expctimeout)
        except:
            print('ERROR: error waiting for "Password:" prompt.')
            node_quit(handler)
            return False

        handler.sendline(password)
        try:
            j = handler.expect(['>', '#'], timeout = expctimeout)
        except:
            print('ERROR: error waiting for [">", "#"] prompt.')
            node_quit(handler)
            return False

        if j == 0:
            # Secret password required
            handler.sendline(secret)
            try:
                handler.expect('#', timeout = expctimeout)
            except:
                print('ERROR: error waiting for "#" prompt.')
                node_quit(handler)
                return False
            return True
        elif j == 1:
            # Nothing to do
            return True
        else:
            # Unexpected output
            node_quit(handler)
            return False
    elif i == 1:
        # Config mode detected, need to exit
        handler.sendline('end')
        try:
            handler.expect('#', timeout = expctimeout)
        except:
            print('ERROR: error waiting for "#" prompt.')
            node_quit(handler)
            return False
        return True
    elif i == 2:
        # Need higher privilege
        handler.sendline('enable')
        try:
            j = handler.expect(['Password:', '#'])
        except:
            print('ERROR: error waiting for ["Password:", "#"] prompt.')
            node_quit(handler)
            return False
        if j == 0:
            # Need do provide secret
            handler.sendline(secret)
            try:
                handler.expect('#', timeout = expctimeout)
            except:
                print('ERROR: error waiting for "#" prompt.')
                node_quit(handler)
                return False
            return True
        elif j == 1:
            # Nothing to do
            return True
        else:
            # Unexpected output
            node_quit(handler)
            return False
    elif i == 3:
        # Nothing to do
        return True
    elif i == 4:
        # First boot detected (node sitting at the initial-config dialog, e.g.
        # exporting an unconfigured node — this is the case that failed in the
        # field with "error waiting for Router> prompt").
        handler.sendline('no')
        try:
            handler.expect('Press RETURN to get started', timeout = longtimeout)
        except:
            print('ERROR: error waiting for "Press RETURN to get started" prompt.')
            node_quit(handler)
            return False
        handler.sendline('\r\n')
        # The node is still settling right after first boot (interface-up
        # messages stream in) and the hostname may not be "Router", so wait
        # generously for ANY exec prompt instead of a literal "Router>".
        try:
            j = handler.expect(['>', '#'], timeout = longtimeout)
        except:
            print('ERROR: error waiting for ">"/"#" prompt.')
            node_quit(handler)
            return False
        if j == 0:
            # User mode -> raise to enable
            handler.sendline('enable')
            try:
                handler.expect('#', timeout = longtimeout)
            except:
                print('ERROR: error waiting for "#" prompt.')
                node_quit(handler)
                return False
        return True
    else:
        # Unexpected output
        node_quit(handler)
        return False

def node_quit(handler):
    if handler.isalive() == True:
        handler.sendline('quit\n')
    handler.close()

def config_get(handler):
    # Clearing all "expect" buffer
    while True:
        try:
            handler.expect('#', timeout = 0.1)
        except:
            break

    # Disable paging
    handler.sendline('terminal length 0')
    try:
        handler.expect('#', timeout = expctimeout)
    except:
        print('ERROR: error waiting for "#" prompt.')
        node_quit(handler)
        return False

    # Getting the config. Collect across any "--More--" pager prompts: even
    # though "terminal length 0" is sent above, a shared console line whose
    # window size was (re)set by an attached HTML5/guacamole terminal can have
    # paging re-enabled mid-output, which used to hang here until timeout ->
    # export failed. Advance past each pager prompt instead.
    handler.sendline('more system:running-config')
    config = ''
    while True:
        try:
            k = handler.expect(['--More--', '#'], timeout = longtimeout)
        except:
            print('ERROR: error waiting for "#" prompt.')
            node_quit(handler)
            return False
        config += handler.before.decode()
        if k == 0:
            handler.send(' ')   # next page
        else:
            break

    # Manipulating the config
    config = re.sub('\x08', '', config, flags=re.DOTALL)                                    # pager backspaces
    config = re.sub(' *--More-- *', '', config, flags=re.DOTALL)                            # leftover pager text
    config = re.sub('\r', '', config, flags=re.DOTALL)                                      # Unix style
    config = re.sub('.*Using [0-9]+ out of [0-9]+ bytes\n', '', config, flags=re.DOTALL)    # Header
    config = re.sub('.*more system:running-config\n', '', config, flags=re.DOTALL)          # Header
    config = re.sub('!\nend.*', '!\nend\n', config, flags=re.DOTALL)                        # Footer
    # Drop the IOSv evaluation banners (the vIOS and vIOSL2 images word them differently):
    # they are image defaults, not user config, and an exported copy would bring them back
    # on every re-import.
    # Drop IOSv evaluation banners and inject explicit `no shutdown` on active
    # Ethernet ports omitted by `more system:running-config`, so exported labs
    # stay self-contained across wipes.
    if _VIOS_HELPERS is not None:
        config = _VIOS_HELPERS.strip_eval_banners(config)
        config = _VIOS_HELPERS.ensure_vios_no_shutdown(config)
    else:
        config = re.sub(r'^banner \w+ \^C\n.*?\^C\n',
                        lambda m: '' if re.search(r'strictly limited to use for evaluation|IOSv - Cisco Systems Confidential', m.group(0)) else m.group(0),
                        config, flags=re.DOTALL | re.MULTILINE)

    return config

def config_put(handler, filename=None):
    # IOS logs CVAC-4-CONFIG_DONE once it has applied the config disk. A loaded host
    # can log CONFIG_DONE well after PLATFORM-5-SIGNATURE_VERIFIED, so wait to full timeout,
    # with fallback verification via _VIOS_HELPERS.
    end = time.time() + timeout
    if _VIOS_HELPERS is not None:
        return _VIOS_HELPERS.verify_and_fallback_config_put(
            handler,
            filename,
            node_login,
            expctimeout=expctimeout,
            longtimeout=longtimeout,
            timeout=timeout,
            normalize_vios=True,
        )
    try:
        i = handler.expect(['CVAC-4-CONFIG_DONE', 'PLATFORM-5-SIGNATURE_VERIFIED'], timeout)
        if i == 1:
            handler.expect('CVAC-4-CONFIG_DONE', timeout = max(end - time.time(), expctimeout))
    except:
        print('ERROR: the node did not report that it applied the startup config.')
        return False
    return True

def unlock(filename):
    # Remove the lock file
    lock = '%s/.lock' %(os.path.dirname(filename))
    if os.path.exists(lock):
        os.remove(lock)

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

# NOTE: the parameter is 'filename' (not the misspelling 'fiename'). main()
# runs in a multiprocessing child; since Python 3.14 the default start method on Linux is
# 'forkserver' (was 'fork'), so the child does NOT inherit globals set in __main__ — the
# global 'filename' is None there. Using the passed-in argument (this param) is what makes
# export work under forkserver; the typo silently read the None global -> "cannot write
# config to file" -> export failed (80060).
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
            rc = config_put(handler, filename)
            if rc != True:
                print('ERROR: failed to push config.')
                node_quit(handler)
                sys.exit(1)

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
    except getopt.GetoptError as e:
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

    timedout = p.is_alive()
    if timedout:
        print('ERROR: timeout occurred.')
        p.terminate()
        p.join(5)

    if action == 'put':
        # Configured or not, the node is not being configured any more
        unlock(filename)

    if timedout or p.exitcode != 0:
        sys.exit(127)

    sys.exit(0)
