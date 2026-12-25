#!/usr/bin/env python3

# config_c8000vcm.py
#
# Import/Export script for c8000v in controller mode.
#
# @author Torbjørn Bang <hei@torbjorn.dev>
# @copyright 2023 Torbjørn Bang
# @license BSD-3-Clause https://github.com/torbbang/eve-ng_c8000vcm/blob/main/LICENSE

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

import getopt, multiprocessing, os, pexpect, re, sys, time

username = 'eveconfigscraper'
password = 'eveconfigscraper'
secret = 'eveconfigscraper'
conntimeout = 3     # Maximum time for console connection
expctimeout = 10    # Maximum time for each short expect
longtimeout = 30    # Maximum time for each long expect
timeout = 60        # Maximum run time (conntimeout is included)

def node_login(handler):
    i = -1
    while i == -1:
        try:
            handler.send('\r')
            i = handler.expect([
                'Username:',
                r'\(config',
                'Uncommitted changes found',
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
        handler.sendline(username)
        try:
            handler.expect('Password:', timeout = expctimeout)
        except:
            print('ERROR: error waiting for "Password:" prompt.')
            node_quit(handler)
            return False

        handler.sendline(password)
        try:
            j = handler.expect(['Enter new password:', '>', '#'], timeout = expctimeout)
        except:
            print('ERROR: error waiting for ["Enter new password:", ">", "#"] prompt.')
            node_quit(handler)
            return False

        if j == 0:
            handler.sendline(password)
            try:
                handler.expect('Confirm password:', timeout = expctimeout)
            except:
                print('ERROR: error waiting for "Confirm password:" prompt.')
                node_quit(handler)
                return False
            handler.sendline(password)
            try:
                handler.expect('#', timeout = expctimeout)
            except:
                print('ERROR: error waiting for "#" prompt.')
                node_quit(handler)
                return False
            return True
        elif j == 1:
            handler.sendline(secret)
            try:
                handler.expect('#', timeout = expctimeout)
            except:
                print('ERROR: error waiting for "#" prompt.')
                node_quit(handler)
                return False
            return True
        elif j == 2:
            return True
        else:
            node_quit(handler)
            return False
    elif i == 1:
        handler.sendline('end')
        try:
            k = handler.expect(['#', 'Uncommitted changes found'], timeout = expctimeout)
        except:
            print('ERROR: error waiting for "#" or "Uncommitted changes found".')
            node_quit(handler)
            return False
        if k == 0:
            return True
        elif k == 1:
            handler.sendline('no')
            try:
                handler.expect('#')
            except:
                print('ERROR: error waiting for "#" prompt after not committing changes.')
                node_quit(handler)
                return False
            return True
        else:
            node_quit(handler)
            return False
    elif i == 2:
        handler.sendline('no')
        try:
            handler.expect('#')
        except:
            print('ERROR: error waiting for "#" prompt after not committing changes.')
            node_quit(handler)
            return False
        return True
    elif i == 3:
        handler.sendline('enable')
        try:
            j = handler.expect(['Password:', '#'], timeout = expctimeout)
        except:
            print('ERROR: error waiting for ["Password:", "#"] prompt.')
            node_quit(handler)
            return False
        if j == 0:
            handler.sendline(secret)
            try:
                handler.expect('#', timeout = expctimeout)
            except:
                print('ERROR: error waiting for "#" prompt.')
                node_quit(handler)
                return False
            return True
        elif j == 1:
            return True
        else:
            node_quit(handler)
            return False
    elif i == 4:
        return True
    else:
        node_quit(handler)
        return False

def node_quit(handler):
    if handler.isalive() == True:
        handler.sendline('exit\n')
    handler.close()

# The root CA for the Day 0 bootstrap. Older code read with expect('#') and kept whatever came
# before the prompt, so a read that caught only the prompt stored the hostname as the CA. Now the
# output is read up to the learned prompt and only PEM certificate blocks are kept. Sources, in
# order: the file the SD-WAN software installs (viptela is the SD-WAN code's original name; the
# IOS XE SD-WAN image keeps that path), then the documented show command.
CA_SOURCES = ['more flash:sdwan/usr/share/viptela/root-ca.crt',
              'show sdwan certificate root-ca-cert']
PEM = re.compile(r'-----BEGIN CERTIFICATE-----\n.*?\n-----END CERTIFICATE-----', re.DOTALL)

def pem_blocks(text):
    text = text.replace('\r', '')
    blocks = []
    for m in PEM.finditer(text):
        lines = [l.strip() for l in m.group(0).split('\n')]
        body = lines[1:-1]
        # a certificate body is base64 only: a syslog line or prompt inside it is not a certificate
        if body and all(re.fullmatch(r'[A-Za-z0-9+/=]+', l) for l in body):
            blocks.append('\n'.join([lines[0]] + body + [lines[-1]]))
    return blocks

def cacert_read(handler):
    # the CA certificates as a list of PEM blocks ([] when none can be read), False when the console failed
    drain(handler)
    handler.sendline('terminal length 0')
    try:
        handler.expect('#', timeout = expctimeout)
    except:
        print('ERROR: error waiting for "#" prompt.')
        node_quit(handler)
        return False
    prompt = prompt_of(handler.before.decode())
    for command in CA_SOURCES:
        handler.sendline(command)
        try:
            handler.expect_exact('\n' + prompt, timeout = longtimeout)
        except:
            print('ERROR: error waiting for the "%s" prompt.' %(prompt))
            node_quit(handler)
            return False
        blocks = pem_blocks(clean_output(handler.before.decode(), command))
        if blocks:
            return blocks
    return []

def day0_bootstrap(config, certs):
    # the cloud-init MIME bootstrap: vinitparam stays placeholders (owner ruling Q13.3); the root CA
    # read from the device goes into ca-certs, one entry per certificate; the config is the boothook
    cablock = ''
    if certs:
        cablock = 'ca-certs:\n  trusted:\n'
        for cert in certs:
            cablock += '  - |\n' + ''.join((4 * ' ') + l + '\n' for l in cert.split('\n'))
        cablock += '  remove-defaults: false\n'
    config = '\n'.join([(2 * ' ') + line for line in config.split('\n')])
    return ('Content-Type: multipart/mixed; boundary="==============u7fnxr6d=============="\n'
            'MIME-Version: 1.0\n'
            '--==============u7fnxr6d==============\n'
            '#cloud-config\n'
            'vinitparam:\n'
            ' - uuid : C8K-00000000-0000-0000-0000-000000000000\n'
            ' - otp : 00000000000000000000000000000000\n'
            ' - vbond : 203.0.113.1\n'
            ' - org : eve-lab\n'
            ' - rcc : true\n'
            + cablock +
            '--==============u7fnxr6d==============\n'
            '#cloud-boothook\n'
            + config + '\n'
            '--==============u7fnxr6d==============--')

def config_get(handler):
    # Day 0: `show sdwan running-config` (pager off, up to the learned prompt, syslog lines
    # dropped); the bootstrap indents every line, so no trailing newline
    config = sdwan_get(handler)
    if config in [False, None]:
        return config
    return config.rstrip('\n')

def config_put(handler):
    try:
        # 17.x: "%IOSXE-5-PLATFORM: R0/0: vip-bootstrap: All daemons up"; newer images:
        # "%SDWAN_BOOTSTRAP-5-SYSTEM_READY: R0/0: vip-confd-startup: All daemons up"
        i = handler.expect([r'%[A-Z_]+-\d-[A-Z_]+: R0/0: vip-[a-z-]+: All daemons up',
           r'%[A-Z_]+-\d-[A-Z_]+: R0/0: vip-[a-z-]+: Error extracting config'], timeout * 8)
    except:
        return False
    return i == 0

# Day 0 reads the SD-WAN config with the pager off up to the prompt learned after login.
# There is no running config export or push for the C8000v (owner ruling Q14, 2026-12-11):
# Day 0 (root CA + SD-WAN config) brings a wiped node back.

# a syslog line; the timestamp may carry the year (service timestamps ... year):
# "*Dec 11 2026 08:20:55.858: %SEC_LOGIN-5-LOGIN_SUCCESS: ..."
STAMP = r'\*?[A-Z][a-z]{2}\s+\d+(\s+\d{4})?\s+\d+:\d+:\d+(\.\d+)?( [A-Z]{2,5})?: %'
SYSLOG = re.compile('^' + STAMP)
# the login message is printed while the first output is on its way and can run into it
# with no line break ("... Fri Dec 11 2026system"): it is cut out wherever it sits
LOGIN_MSG = re.compile(STAMP + r'SEC_LOGIN-5-LOGIN_SUCCESS: Login Success( \[[^\]\n]*\])*'
                       r' at \d+:\d+:\d+ \S+ [A-Z][a-z]{2} [A-Z][a-z]{2} +\d+ \d{4}')

def prompt_of(before):
    # the prompt is the last line before "#": "terminal length 0\r\nRouter" -> "Router#"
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

def drain(handler):
    while True:
        try:
            handler.expect('#', timeout = 0.1)
        except:
            break

def show_prompt(handler):
    # pager off; the prompt learned from the answer, or False
    drain(handler)
    handler.sendline('terminal length 0')
    try:
        handler.expect('#', timeout = expctimeout)
    except:
        print('ERROR: error waiting for "#" prompt.')
        node_quit(handler)
        return False
    return prompt_of(handler.before.decode())

def show_read(handler, prompt, command):
    handler.sendline(command)
    try:
        handler.expect_exact('\n' + prompt, timeout = longtimeout)
    except:
        print('ERROR: error waiting for the "%s" prompt.' %(prompt))
        node_quit(handler)
        return False
    return clean_output(handler.before.decode(), command)

def strip_preamble(config):
    # IOS XE prints its own '% ...' messages (e.g. '% Error using the collection', 0-3 times
    # per run) between the command echo and the config. Drop them, and blank lines, only
    # before the first config line: '%' lines in the body (banners) are config.
    lines = config.split('\n')
    i = 0
    while i < len(lines) and (lines[i].strip() == '' or lines[i].lstrip().startswith('%')):
        i += 1
    return '\n'.join(lines[i:])

def sdwan_get(handler):
    prompt = show_prompt(handler)
    if prompt is False:
        return False
    config = show_read(handler, prompt, 'show sdwan running-config')
    if config is False:
        return False
    config = strip_preamble(config)
    if config == '':
        print('ERROR: the running config is empty.')
        return False
    return config

def usage():
    print('Usage: %s <standard options>' %(sys.argv[0]))
    print('Standard Options:')
    print('-a <s>    *Action can be:')
    print('           - get: get the startup-configuration and push it to a file')
    print('           - put: wait for the Day 0 bootstrap to finish')
    print('-f <s>    *File')
    print('-p <n>    *Console port')
    print('-t <n>     Timeout (default = %i)' %(timeout))
    print('* Mandatory option')

def now():
    return int(round(time.time() * 1000))

def main(action, filename, port):
    handler = None
    try:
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
            certs = cacert_read(handler)
            if certs is False:
                print('ERROR: failed to retrieve the root CA.')
                node_quit(handler)
                sys.exit(1)
            if not certs:
                print('WARNING: no root CA found on the device; the bootstrap has no ca-certs block.')
            outConfig = day0_bootstrap(config, certs)

            try:
                fd = open(filename, 'a')
                fd.write(outConfig)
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

            lock = '%s/.lock' %(os.path.dirname(filename))
            if os.path.exists(lock):
                os.remove(lock)

            configured = '%s/.configured' %(os.path.dirname(filename))
            if not os.path.exists(configured):
                open(configured, 'a').close()

        node_quit(handler)
        sys.exit(0)

    except Exception as e:
        print('ERROR: got an exception')
        print(type(e))
        print(e.args)
        print(e)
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

    end_before = now() + timeout * 1000
    p = multiprocessing.get_context("fork").Process(target=main, name="Main", args=(action, filename, port))
    p.start()

    while (p.is_alive() and now() < end_before):
        time.sleep(1)

    if p.is_alive():
        print('ERROR: timeout occurred.')
        p.terminate()
        sys.exit(127)

    if p.exitcode != 0:
        sys.exit(127)

    sys.exit(0)
