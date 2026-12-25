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
                handler.sendline(cand)
                continue
            break
    return False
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
            # Secret password required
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
            # Need do provide secret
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
            # Need do provide secret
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

quiet = 90          # Console silence after the system starts that counts as booted
step = 5            # Seconds between checks for console output

def config_put(handler):
    # The ASAv reads its day0 config on the boot after its first one: the first boot prints
    # "Initial bootup detected", sets up the disk and reboots. A stop before that boot is over
    # must leave the node unconfigured, so the next start attaches the config disk again.
    # The node counts as configured once a boot without that line reaches the CLI. An image
    # whose system console is on VGA goes silent once the system starts; that silence (no
    # output at all, the console still connected) counts as well.
    end = time.time() + timeout
    first = False       # this boot is a first boot
    system = False      # this boot has started the system
    initial = False     # "Initial bootup detected" seen since the last system start
    heard = time.time() # last time the console printed anything
    size = -1           # unmatched console output at the last check
    while True:
        left = end - time.time()
        if left <= 0:
            break
        try:
            i = handler.expect([
                'Initial bootup detected',
                'Booting',
                'IO memory blocks requested',
                r"Type help or '\?' for a list of available commands",
                r'[\r\n][\w.-]+> ',
                pexpect.TIMEOUT], timeout = min(left, step))
        except:
            break
        now = time.time()
        if i != 5:
            heard = now
        if i == 0:
            first = True
            initial = True
        elif i == 1:
            first = False
            system = False
            initial = False
        elif i == 2:
            if system:
                # a second system start with no boot line in between: a new boot, which is a
                # first boot only if it said so
                first = initial
            system = True
            initial = False
        elif i in (3, 4):
            if system and not first:
                return True
        else:
            n = len(getattr(handler, 'buffer', '') or '')
            if n != size:
                size = n
                heard = now
            elif system and not first and now - heard >= quiet and handler.isalive():
                return True
    print('ERROR: the node did not finish the boot that reads its day0 config.')
    return False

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
            rc = config_put(handler)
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
