#!/usr/bin/env python3

# scripts/config_asa.py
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

import getopt, multiprocessing, os, pexpect, re, stat, sys, time

username = 'admin'
password = 'admin'
secret = ''
conntimeout = 3     # Maximum time for console connection
expctimeout = 10    # Maximum time for each short expect
longtimeout = 30    # Maximum time for each long expect
timeout = 60        # Maximum run time (conntimeout is included)

def node_login(handler):
    # Send an empty line, and wait for the login prompt
    i = -1
    while i == -1:
        try:
            handler.send('\r')
            i = handler.expect([
                'login:',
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
            j = handler.expect(['Password:', '#'], timeout = expctimeout)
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
            i = handler.expect('System Ready', timeout = 5)
        except pexpect.EOF:
            return False
        except Exception:
            if not handler.isalive():
                return False
            i = -1
            time.sleep(0.2)

    if i == 0:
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
    handler.sendline('paginate false')
    try:
        handler.expect('#', timeout = expctimeout)
    except:
        print('ERROR: error waiting for "#" prompt.')
        node_quit(handler)
        return False

    # Getting the config (advance defensively past any pager prompts)
    handler.sendline('show running-config')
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
            handler.send(' ')
        else:
            break

    # Manipulating the config
    config = re.sub('\x08', '', config, flags=re.DOTALL)
    config = re.sub(' *--More-- *', '', config, flags=re.DOTALL)
    config = re.sub('\r', '', config, flags=re.DOTALL)                                      # Unix style
    config = re.sub('.*show running-config\n', '', config, flags=re.DOTALL)     # Header
    config = re.sub(r'\n[^\n]*#\s*$', '\n', config)  # Strip only trailing CLI prompt line
    if config and not config.endswith('\n'):
        config += '\n'

    return config

def config_put(handler, config):
    # Got to configure mode
    handler.sendline('config')
    try:
        handler.expect(r'\(config', timeout = expctimeout)
    except:
        print('ERROR: error waiting for "(config prompt.')
        node_quit(handler)
        return False

    # Pushing the config
    for line in config.splitlines():
        handler.sendline(line)
        try:
            handler.expect('\r\n', timeout = longtimeout)
        except:
            print('ERROR: error waiting for EOL.')
            node_quit(handler)
            return False

    # Commit ConfD transaction cleanly before leaving config mode
    handler.sendline('commit')
    try:
        c = handler.expect([
            'Commit complete',
            'No modifications to commit',
            r'Proceed\?',
            'Aborted:',
            '#'], timeout = longtimeout)
    except:
        print('ERROR: error waiting for commit completion.')
        node_quit(handler)
        return False

    if c == 2:
        handler.sendline('yes')
        try:
            handler.expect(['Commit complete', '#'], timeout = longtimeout)
        except:
            print('ERROR: error waiting for commit confirmation.')
            node_quit(handler)
            return False
    elif c == 3:
        print('ERROR: commit aborted by device.')
        node_quit(handler)
        return False

    i = -1
    try:
        handler.sendline('end')
        i = handler.expect([
            'CANCEL',
            '#'], timeout = expctimeout)
    except:
        print('ERROR: error waiting for prompt.')
        node_quit(handler)
        return False

    if i == 0:
        handler.sendline('Yes')
        try:
            handler.expect('#', timeout = longtimeout)
        except:
            print('ERROR: error waiting for "#" prompt.')
            node_quit(handler)
            return False

    return True

# The running config: read with the pager off up to the prompt learned after login, and
# pushed after the boot from <node dir>/running-config with config/commit.

RUNNING_FILE = 'running-config'
# a syslog line; the timestamp may carry the year (service timestamps ... year):
# "*Dec 11 2026 08:20:55.858: %SEC_LOGIN-5-LOGIN_SUCCESS: ..."
STAMP = r'\*?[A-Z][a-z]{2}\s+\d+(\s+\d{4})?\s+\d+:\d+:\d+(\.\d+)?( [A-Z]{2,5})?: %'
SYSLOG = re.compile('^' + STAMP)
# the login message is printed while the first output is on its way and can run into it
# with no line break ("... Fri Dec 11 2026system"): it is cut out wherever it sits
LOGIN_MSG = re.compile(STAMP + r'SEC_LOGIN-5-LOGIN_SUCCESS: Login Success( \[[^\]\n]*\])*'
                       r' at \d+:\d+:\d+ \S+ [A-Z][a-z]{2} [A-Z][a-z]{2} +\d+ \d{4}')

def prompt_of(before):
    # the prompt is the last line before "#": "paginate false\r\nvsmart" -> "vsmart#"
    line = before.replace('\r', '').split('\n')[-1].strip()
    return line + '#'

def clean_output(raw, command):
    # drop the echoed command (and what came before it), syslog lines and the blank tail
    text = LOGIN_MSG.sub('', raw.replace('\r', ''))
    lines = text.split('\n')
    for i, line in enumerate(lines):
        if line.strip().endswith(command):
            lines = lines[i + 1:]
            break
    lines = [l for l in lines if not SYSLOG.match(l)]
    while lines and lines[-1].strip() == '':
        lines.pop()
    while lines and lines[0].strip() == '':
        lines.pop(0)
    if not lines:
        return ''
    return '\n'.join(lines) + '\n'

def is_seed(text):
    t = text.lstrip('\ufeff \t\r\n').lower()
    return t.startswith('#cloud-config') or t.startswith('content-type: multipart/') or t.startswith('mime-version:')

def running_path(filename):
    return os.path.join(os.path.dirname(filename), RUNNING_FILE)

def read_node_file(path):
    # a file of the node dir (writable by the web tier): no symlink, a regular file only
    fd = os.open(path, os.O_RDONLY | getattr(os, 'O_NOFOLLOW', 0) | getattr(os, 'O_NONBLOCK', 0))
    try:
        if not stat.S_ISREG(os.fstat(fd).st_mode):
            raise IOError('%s is not a regular file' %(path))
        with os.fdopen(fd, 'r', closefd = False) as fh:
            return fh.read()
    finally:
        os.close(fd)

def drain(handler):
    while True:
        try:
            handler.expect('#', timeout = 0.1)
        except:
            break

def running_get(handler):
    drain(handler)
    handler.sendline('paginate false')
    try:
        handler.expect('#', timeout = expctimeout)
    except:
        print('ERROR: error waiting for "#" prompt.')
        node_quit(handler)
        return False
    prompt = prompt_of(handler.before.decode())
    handler.sendline('show running-config')
    try:
        handler.expect_exact('\n' + prompt, timeout = longtimeout)
    except:
        print('ERROR: error waiting for the "%s" prompt.' %(prompt))
        node_quit(handler)
        return False
    config = clean_output(handler.before.decode(), 'show running-config')
    if config == '':
        print('ERROR: the running config is empty.')
        return False
    return config

# a config-mode prompt: "(config)#", "(config-system)#", and the "(cfg-...)#" submodes a
# paste can end in (seen live on .118: "c8k-1(cfg-call-home-profile)#")
CFG_PROMPT = r'\((config|cfg)[^)]*\)#'

def running_put(handler, config):
    drain(handler)
    handler.sendline('config')
    try:
        handler.expect(CFG_PROMPT, timeout = longtimeout)
    except:
        print('ERROR: error waiting for the "(config)#" prompt.')
        node_quit(handler)
        return False
    for line in config.splitlines():
        if line.strip() == '':
            continue
        handler.sendline(line)
        try:
            handler.expect('\r\n', timeout = longtimeout)
        except:
            print('ERROR: error waiting for EOL.')
            node_quit(handler)
            return False
    # every line is in: wait for the config prompt, then commit
    try:
        handler.expect(CFG_PROMPT, timeout = longtimeout)
    except:
        pass
    drain(handler)
    handler.sendline('commit')
    try:
        handler.expect(CFG_PROMPT, timeout = longtimeout * 4)
    except:
        print('ERROR: error waiting for the commit to end.')
        node_quit(handler)
        return False
    answer = handler.before.decode()
    failed = re.search(r'Aborted|% ?Error|Failed', answer) is not None
    if failed:
        print('ERROR: the commit failed:')
        print(answer.replace('\r', ''))
    handler.sendline('end')
    try:
        i = handler.expect(['Uncommitted changes found', '#'], timeout = longtimeout)
    except:
        print('ERROR: error waiting for "#" prompt.')
        node_quit(handler)
        return False
    if i == 0:
        handler.sendline('no')
        try:
            handler.expect('#', timeout = longtimeout)
        except:
            print('ERROR: error waiting for "#" prompt.')
            node_quit(handler)
            return False
    return not failed

def usage():
    print('Usage: %s <standard options>' %(sys.argv[0]));
    print('Standard Options:');
    print('-a <s>    *Action can be:')
    print('           - get: get the startup-configuration and push it to a file')
    print('           - get_running: get the running configuration and push it to a file')
    print('           - put: put the file as startup-configuration, then the saved running configuration')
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
        elif action == 'get_running':
            rc = node_login(handler)
            if rc != True:
                print('ERROR: failed to login.')
                node_quit(handler)
                sys.exit(1)
            config = running_get(handler)
            if config in [False, None]:
                print('ERROR: failed to retrieve the running config.')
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
            # Login to the device and get a privileged prompt
            rc = node_firstlogin(handler)
            if rc != True:
                print('ERROR: failed to login.')
                node_quit(handler)
                sys.exit(1)

            # the startup config, unless it is a cloud-init seed (the Day 0 the node booted
            # with), then the saved running config
            config = ''
            if os.path.exists(filename):
                try:
                    config = read_node_file(filename)
                except:
                    print('ERROR: cannot read config from file.')
                    node_quit(handler)
                    sys.exit(1)
            running = None
            if os.path.exists(running_path(filename)):
                try:
                    running = read_node_file(running_path(filename))
                except:
                    print('ERROR: cannot read the running config.')
                    node_quit(handler)
                    sys.exit(1)

            rc = node_login(handler)
            if rc != True:
                print('ERROR: failed to login.')
                node_quit(handler)
                sys.exit(1)

            if config != '' and not is_seed(config):
                rc = config_put(handler, config)
                if rc != True:
                    print('ERROR: failed to push config.')
                    node_quit(handler)
                    sys.exit(1)

            if running is not None:
                if running_put(handler, running) != True:
                    print('ERROR: failed to push the running config.')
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
    if action not in ['get', 'get_running', 'put']:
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
    if action in ['get', 'get_running'] and os.path.exists(filename):
        usage()
        print('ERROR: destination file already exists.')
        sys.exit(1)
    if action == 'put' and not os.path.exists(filename) and not os.path.exists(running_path(filename)):
        usage()
        print('ERROR: source file does not already exist.')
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
