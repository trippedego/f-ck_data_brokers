"""A one-tool MCP server for form filling: the code a site has just emailed you.

  codes.py ADDRESS DOMAIN

Only mail to ADDRESS from DOMAIN or a request service, arriving after this started, is looked at, and only the code is
given back, never the mail.
"""

import email
import email.policy
import email.utils
import json
import re
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src'))
sys.path.insert(1, str(Path(__file__).resolve().parent))

import verify  # noqa: E402
from fuck_data_brokers import addresses, inbound  # noqa: E402

WAIT = 120
TOOL = {'name': 'get_code', 'description': 'The verification code this site just emailed. Waits for it to arrive.',
        'inputSchema': {'type': 'object', 'properties': {}}}


def code_in(text):
    found = re.search(r'(?:code|pin|passcode)\b\D{0,80}?(?<![\w-])(\d{4,8})(?![\w-])', text, re.I) or re.search(
        r'(?<![\w-])(\d{4,8})(?![\w-])(?=\D{0,40}\bis your\b)', text, re.I)
    return found[1] if found else ''


def latest(box, domains, since):
    for folder in ['INBOX'] + inbound.junk_folders(box):
        if box.select(folder, readonly=True)[0] != 'OK':
            continue
        for domain in domains:
            for number in reversed(box.search(None, 'SINCE', inbound.imap_day(since - 86400), 'FROM', '"%s"' % domain)[1][0].split()):
                raw = next((p[1] for p in box.fetch(number, '(BODY.PEEK[])')[1] if isinstance(p, tuple)), None)
                message = email.message_from_bytes(raw or b'', policy=email.policy.default)
                arrived = email.utils.parsedate_to_datetime(str(message['Date'])).timestamp() if message['Date'] else 0
                if arrived < since or not verify.inside(addresses.email_domain(addresses.sender(message['From'])), domains):
                    continue
                part = message.get_body(('plain', 'html'))
                code = code_in(str(message['Subject']) + ' ' + re.sub(r'<style.*?</style>|<[^>]+>', ' ', part.get_content() if part else '', flags=re.S))
                if code:
                    return code
    return ''


def wait_for_code(address, domain, since, connect=None, sleep=time.sleep):
    secret, domains = verify.accounts().get(address), [domain, *inbound.PLATFORMS]
    if not secret:
        return 'No access to that mailbox. Do not submit; say a code was needed.'
    end = time.time() + WAIT
    while True:
        with inbound.reach(connect, 'imap.gmail.com', {'host': 'imap.gmail.com', 'port': 993, 'implicit': True, 'user': address}) as box:
            box.login(address, secret)
            code = latest(box, domains, since)
        if code or time.time() > end:
            return code or 'No code arrived. Do not submit; say a code was needed.'
        sleep(8)


def serve(address, domain):
    started = time.time() - 60
    for line in sys.stdin:
        ask = json.loads(line)
        method = ask.get('method')
        if 'id' not in ask:
            continue
        if method == 'initialize':
            result = {'protocolVersion': ask['params']['protocolVersion'], 'capabilities': {'tools': {}},
                      'serverInfo': {'name': 'codes', 'version': '1'}}
        elif method == 'tools/list':
            result = {'tools': [TOOL]}
        elif method == 'tools/call':
            try:
                text = wait_for_code(address, domain, started)
            except Exception as problem:
                text = 'Could not read the mailbox: ' + type(problem).__name__
            result = {'content': [{'type': 'text', 'text': text}]}
        else:
            result = {}
        print(json.dumps({'jsonrpc': '2.0', 'id': ask['id'], 'result': result}), flush=True)


if __name__ == '__main__':
    serve(*sys.argv[1:3])
