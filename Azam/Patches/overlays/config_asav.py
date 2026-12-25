#!/usr/bin/env python3

# scripts/config_asav.py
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

import getopt, multiprocessing, os, pexpect, re, sys, time

username = 'admin'
password = 'cisco'
secret = ''
conntimeout = 3     # Maximum time for console connection
expctimeout = 10    # Maximum time for each short expect
longtimeout = 30    # Maximum time for each long expect
timeout = 60        # Maximum run time (conntimeout is included)

def _try_enable_secret(handler):
    candidates = []
    for c in (secret, 'Cisco1@3', 'cisco'):
        if c not in candidates:
            candidates.append(c)
    for cand in candidates:
        handler.sendline(cand)
        for _ in range(3):
            try:
                k = handler.expect([
                    '#',
                    'Repeat Password:',
                    'Passwords do not match',
                    'Invalid password',
                    r'Enter\s+Password:',
                    'Password:',
                ], timeout=expctimeout)
            except Exception:
                return False
            if k == 0:
                return True
            if k == 1:
                # Fresh ASAv 9.24+ prompts Repeat Password on initial enable setup
                handler.sendline(cand)
                continue
            break
    return False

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
                '#'], timeout = 5)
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
            if not _try_enable_secret(handler):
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
            j = handler.expect(['Password:', '#'], timeout = expctimeout)
        except:
            print('ERROR: error waiting for ["Password:", "#"] prompt.')
            node_quit(handler)
            return False
        if j == 0:
            if not _try_enable_secret(handler):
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
    else:
        # Unexpected output
        node_quit(handler)
        return False

def node_firstlogin(handler):
    # Send an empty line, and wait for the login prompt
    i = -1
    while i == -1:
        try:
            handler.send('\r')
            i = handler.expect('ciscoasa>', timeout = 5)
        except pexpect.EOF:
            return False
        except Exception:
            if not handler.isalive():
                return False
            i = -1
            time.sleep(0.2)

    if i == 0:
        # Need higher privilege
        handler.sendline('enable')
        try:
            j = handler.expect(['Password:', '#'], timeout = expctimeout)
        except:
            print('ERROR: error waiting for ["Password:", "#"] prompt.')
            node_quit(handler)
            return False
        if j == 0:
            if not _try_enable_secret(handler):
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
    handler.sendline('terminal pager 0')
    try:
        handler.expect('#', timeout = expctimeout)
    except:
        print('ERROR: error waiting for "#" prompt.')
        node_quit(handler)
        return False

    # Getting the config
    handler.sendline('more system:running-config')
    try:
        handler.expect('#', timeout)
    except:
        print('ERROR: error waiting for "#" prompt.')
        node_quit(handler)
        return False
    config = handler.before.decode()

    # Manipulating the config
    config = re.sub('\r', '', config, flags=re.DOTALL)                                      # Unix style
    config = re.sub('.*: Saved\n', '', config, flags=re.DOTALL)     # Header
    config = re.sub(': end.*', ': end\n', config, flags=re.DOTALL)  # Footer

    return config

def config_put(handler, cfg_text=None):
    lines = []
    target_host = None
    if cfg_text:
        for raw in cfg_text.splitlines():
            s = raw.strip()
            if not s or s.startswith('!') or s.startswith('ASA Version'):
                continue
            if s.startswith('hostname ') and len(s.split()) >= 2:
                target_host = s.split()[1]
            lines.append(s)

    if not lines:
        try:
            handler.expect('>', timeout)
        except Exception:
            return False
        return True

    if not node_login(handler):
        return False

    if target_host:
        handler.sendline('')
        try:
            handler.expect('#', timeout=expctimeout)
            if target_host in handler.before.decode(errors='ignore'):
                return True
        except Exception:
            pass

    handler.sendline('configure terminal')
    try:
        handler.expect(r'\(config\)#', timeout=expctimeout)
    except Exception:
        return False

    for line in lines:
        if line == 'end':
            continue
        handler.sendline(line)
        try:
            k = handler.expect([r'\[confirm\]', r'\(config[^\)]*\)#', r'#'], timeout=expctimeout)
            if k == 0:
                handler.sendline('')
                handler.expect([r'\(config[^\)]*\)#', r'#'], timeout=expctimeout)
        except Exception:
            return False

    handler.sendline('end')
    try:
        handler.expect('#', timeout=expctimeout)
        handler.sendline('write memory')
        handler.expect([r'\[OK\]', '#'], timeout=longtimeout)
    except Exception:
        return False
    return True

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
            with open(filename, 'r', encoding='utf-8', errors='ignore') as fd:
                cfg_text = fd.read()
            rc = config_put(handler, cfg_text)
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
        node_quit(handler)
        return False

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

    if p.is_alive():
        # Timeout occurred
        print('ERROR: timeout occurred.')
        p.terminate()
        sys.exit(127)

    if p.exitcode != 0:
        sys.exit(127)

    sys.exit(0)
