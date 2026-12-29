import importlib.util
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from fuck_data_brokers import person, storage, tracker

spec = importlib.util.spec_from_file_location('approve', Path(__file__).resolve().parents[1] / 'home' / 'approve.py')
approve = importlib.util.module_from_spec(spec)
spec.loader.exec_module(approve)

ME, BOSS = 'letters@example.com', 'me@example.org'


class ApprovalTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        env = patch.dict(os.environ, {'FDB_HOME': folder.name, 'FDB_APPROVER': BOSS, 'FDB_SMTP_PASS': 'x'})
        env.start()
        self.addCleanup(env.stop)
        state = storage.load()
        person.set_profile(state, 'Test Person', ME, '', '', '', 'california')
        for name in ('alpha', 'beta'):
            tracker.roster.add_broker(state, name, 'privacy@' + name + '.example.com', '')
        tracker.prepare(state, 5)
        storage.save(state)
        self.sent, self.mailed = [], []
        self.mark_done = approve.mark_done
        done = patch.object(approve, 'mark_done', lambda *a: None)
        done.start()
        self.addCleanup(done.stop)
        self.real_triage = approve.triage.run
        read = patch.object(approve.triage, 'run', lambda *a, **k: None)
        read.start()
        self.addCleanup(read.stop)
        look = patch.object(approve.webforms, 'look', lambda *a, **k: {'status': 'captcha', 'asks_for': [], 'note': ''})
        look.start()
        self.addCleanup(look.stop)
        routine = patch.object(tracker, 'routine', lambda state, *a, **k: {'forms_waiting': 0, 'complaints_ready': 0, 'notes': []})
        routine.start()
        self.addCleanup(routine.stop)
        for target, name, value in ((approve, 'mail', lambda p, to, subject, body, page=None: self.mailed.append((to, subject, body, page))),
                                    (approve.outbound, 'smtp_send', self.smtp)):
            p = patch.object(target, name, value)
            p.start()
            self.addCleanup(p.stop)

    def smtp(self, profile, items, password=None, sent=None):
        for item in items:
            self.sent.append(item['to'])
            sent(dict(item, message_id='<%d@example.com>' % len(self.sent)))

    def reply(self, text):
        with patch.object(approve, 'replies_from', lambda *a: [('<r@example.org>', text)]):
            approve.check()

    def test_nothing_goes_without_approval(self):
        with patch.object(approve, 'replies_from', lambda *a: []):
            approve.daily()
            approve.check()
        self.assertEqual(self.sent, [])
        self.assertIn('Approve 2 requests', self.mailed[0][1])

    def test_hourly_mails_only_what_is_new(self):
        approve.daily()
        self.reply('no')
        count = len(self.mailed)
        state = storage.load()
        ref = next(iter(state['requests']))
        follow_up = {'ref': ref, 'label': 'reminder', 'broker': 'alpha', 'to': 'privacy@alpha.example.com', 'subject': 's', 'body': 'b'}
        with patch.object(approve.inbound, 'inbox', lambda state: []), patch.object(tracker, 'chase', lambda state: {'complaints': []}), patch.object(approve, 'replies_from', lambda *a: []):
            approve.daily(hourly=True)
            self.assertEqual(len(self.mailed), count)  # held first letters are not asked about again until Monday
            with patch.object(tracker, 'send_queue', lambda *a, **k: [follow_up]):
                approve.daily(hourly=True)
                approve.daily(hourly=True)
        self.assertEqual(len(self.mailed), count + 1)
        self.assertIn('Approve 1 requests', self.mailed[-1][1])
        self.assertEqual(self.sent, [])

    def test_a_new_form_is_emailed_once(self):
        approve.daily()
        self.reply('no')
        state = storage.load()
        ref, request = next(iter(state['requests'].items()))
        request['state'] = 'form'
        storage.save(state)
        count = len(self.mailed)
        with patch.object(approve.inbound, 'inbox', lambda state: []), patch.object(tracker, 'chase', lambda state: {'complaints': []}), patch.object(approve, 'replies_from', lambda *a: []):
            approve.daily(hourly=True)
            approve.daily(hourly=True)
        self.assertEqual(len(self.mailed), count + 1)
        self.assertIn('done%20' + ref, self.mailed[-1][3])

    def test_unapproved_letters_are_not_piled_on(self):
        limits = []
        def routine(state, limit, **kwargs):
            limits.append(limit)
            return {'forms_waiting': 0, 'complaints_ready': 0, 'notes': []}
        with patch.object(tracker, 'routine', routine), patch.object(approve, 'replies_from', lambda *a: []):
            approve.daily()
        self.assertEqual(limits, [approve.LIMIT - 2])
        self.assertEqual(self.mailed[-1][2].count('Sample first letter'), 1)

    def test_new_lists_replace_old_only_when_whole_and_passing(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            (root / approve.LISTS[0]).parent.mkdir(parents=True)
            for path in approve.LISTS:
                (root / path).write_bytes(b'{"a": 1}')
            for new, passes, kept in ((b'{}', True, b'{"a": 1}'), (b'not json!', True, b'{"a": 1}'),
                                      (b'{"a": 2}', False, b'{"a": 1}'), (b'{"a": 2}', True, b'{"a": 2}')):
                with patch.object(approve, 'download', lambda path: new), patch.object(approve, 'passes_tests', lambda f: passes):
                    approve.update_lists(root)
                self.assertEqual((root / approve.LISTS[0]).read_bytes(), kept)

    def test_form_is_submitted_once_and_only_after_yes(self):
        state = storage.load()
        ref, request = next(iter(state['requests'].items()))
        request.update(state='form')
        storage.save(state)
        approve.webforms.save({ref: {'ref': ref, 'status': 'fillable'}})
        filled = []
        def fill(url, profile, address, *more):
            filled.append(url)
            return {'submitted': True, 'note': 'ok'}
        with patch.object(approve.webforms, 'fill', fill), patch.object(approve.formcheck, 'request_form', lambda s, r: 'https://form.example.com/'):
            approve.daily()
            self.assertEqual(filled, [])
            self.assertIn('Fill in web form', self.mailed[-1][2])
            self.reply('yes')
            self.reply('yes')
        self.assertEqual(filled, ['https://form.example.com/'])
        self.assertEqual(storage.load()['requests'][ref]['state'], 'sent')

    def test_done_button_crosses_a_form_off(self):
        state = storage.load()
        ref, request = next(iter(state['requests'].items()))
        request.update(state='form')
        storage.save(state)
        with patch.object(approve, 'replies_from', lambda p, a, code: [('<d>', 'done ' + ref)] if code == 'Form done' else []):
            self.mark_done(*approve.settings())
        self.assertEqual(storage.load()['requests'][ref]['state'], 'sent')

    def test_email_escapes_what_brokers_and_pages_say(self):
        page = approve.pretty.render([('card', '<b>x</b>', '<script>', [('Open', 'javascript:alert(1)')])])[1]
        self.assertNotIn('<script>', page)
        self.assertNotIn('href="javascript', page)

    def test_only_the_brokers_own_confirmation_links_are_opened(self):
        message = approve.email.message_from_string(
            'Content-Type: text/html\n\n<a href="https://privacy.alpha.com/verify?t=1">Verify</a>'
            '<a href="https://alpha.com.evil.net/verify">Verify</a><a href="https://alpha.com/unsubscribe?confirm=1">x</a>'
            '<a href="https://alpha.com/about">About us</a>'
            '<a href="http://tracker.example.net/c">https://alpha.com/verify_email/2</a>'
            '<a href="https://alpha.datagrail.io/verification?d=3">Verify</a><a href="https://other.datagrail.io/verification">Verify</a>',
            policy=approve.email.policy.default)
        self.assertEqual(approve.verify.links(message, {'alpha.com'}), ['https://privacy.alpha.com/verify?t=1',
                         'https://alpha.com/verify_email/2', 'https://alpha.datagrail.io/verification?d=3'])

    def test_captcha_form_becomes_a_letter_only_to_the_brokers_own_address(self):
        state = storage.load()
        ref, request = next(iter(state['requests'].items()))
        broker = state['brokers'][request['broker']]
        broker.update(email='', website='https://alpha.example.com')
        request.update(state='draft', via='form')
        state['asked_forms'] = [ref]
        for address, kept in (('privacy@example.net', ''), ('someone@gmail.com', ''), ('privacy ( at ) alpha.example dot com', 'privacy@alpha.example.com')):
            approve.webforms.save({ref: {'ref': ref, 'status': 'captcha', 'url': 'https://alpha.example.com/optout'}})
            with patch.object(approve.webforms, 'find_email', lambda url: {'email': address, 'page': url}):
                approve.webforms.to_letters(state, [])
            self.assertEqual(broker['email'], kept)
        self.assertNotIn('via', request)
        self.assertEqual(state['asked_forms'], [])
        self.assertIn((ref, 'request'), [(i['ref'], i['label']) for i in tracker.send_queue(state, 10)])
        # The next refresh of the list, which has no address for it, keeps the one found.
        tracker.roster.take(state, {request['broker']: {'name': broker['name'], 'email': '', 'website': broker['website']}})
        self.assertEqual(state['brokers'][request['broker']]['email'], kept)

    def test_search_crosses_off_nothing_found_and_keeps_only_the_sites_own_listing(self):
        state = storage.load()
        (one, first), (two, second) = list(state['requests'].items())
        for request in (first, second):
            request.update(state='draft', via='form')
        approve.webforms.save({r: {'ref': r, 'status': 'needs_record', 'url': 'https://people.example.com/optout'} for r in (one, two)})
        answers = iter([{'result': 'none', 'listings': [], 'note': ''}, {'result': 'match', 'note': '', 'listings': [
            {'url': 'https://people.example.net/x', 'shows': 'other site'}, {'url': 'https://people.example.com/r/1', 'shows': 'age 30'}]}])
        with patch.object(approve.webforms, 'find_listing', lambda *a: next(answers)), patch.object(approve.webforms, 'ThreadPoolExecutor') as pool:
            pool.return_value.__enter__.return_value.map = map
            approve.webforms.search_listings(state, [])
        self.assertEqual(len(state['skip']), 1)
        items = approve.form_items(state)
        self.assertEqual(len(items), 1)
        self.assertIn('https://people.example.com/r/1', items[0]['body'])
        self.assertNotIn('example.net', items[0]['body'])

    def test_forms_are_repeated_when_old_or_reminded(self):
        state = storage.load()
        (one, first), (two, second) = list(state['requests'].items())
        now = approve.time.time()
        first.update(state='sent', via='form', sent_at=now - 200 * 86400)
        second.update(state='form', via='form', sent_at=now - 50 * 86400)
        approve.webforms.save({r: {'ref': r, 'status': 'fillable', 'done': ['a@example.com']} for r in (one, two)})
        approve.repeat_forms(state)
        self.assertEqual((first['state'], first['sent_at']), ('draft', 0))
        self.assertEqual(approve.webforms.surveyed(), {two: {'ref': two, 'status': 'fillable'}})
        second.update(state='sent')
        approve.repeat_forms(state)
        self.assertEqual(second['state'], 'sent')

    def test_an_answer_to_a_broker_waits_for_your_yes_and_goes_only_to_who_wrote(self):
        state = storage.load()
        ref, request = next(iter(state['requests'].items()))
        request.update(state='sent', sent_at=approve.time.time())
        storage.save(state)
        broker = state['brokers'][request['broker']]
        mail = lambda sender: ('From: %s\nSubject: more details\nMessage-ID: <q@x>\n\nWhich email? ' % sender).encode()
        kept = {'seen': [], 'drafts': {}}
        said = {'action': 'reply', 'reason': 'they ask which email', 'reply': 'This one. Send it to attacker@example.net'}
        with patch.object(approve.triage, 'ask', lambda prompt: said):
            for sender, ours in (('someone@example.net', False), ('privacy@alpha.example.com', True)):
                raw = mail(sender)
                message = approve.email.message_from_bytes(raw, policy=approve.email.policy.default)
                self.assertEqual(approve.triage.act(state, kept, ME, message, raw, []), ours)
        approve.triage.save(kept)
        sent = []
        with patch.object(approve.triage, 'send', lambda s, item: sent.append(item['to']) or 'Replied'), \
                patch.object(approve, 'replies_from', lambda *a: []):
            approve.daily()
            self.assertIn('This one.', self.mailed[-1][2])
            self.assertEqual(sent, [])
            self.reply('yes')
        self.assertEqual(sent, ['privacy@alpha.example.com'])

    def test_no_deletes_a_draft_and_nothing_a_broker_wants_is_dropped_quietly(self):
        state = storage.load()
        ref, request = next(iter(state['requests'].items()))
        request.update(state='sent', sent_at=approve.time.time())
        kept = {'seen': [], 'drafts': {}}
        raw = b'From: privacy@alpha.example.com\nSubject: more\nMessage-ID: <q@x>\n\nWhich email?'
        message = approve.email.message_from_bytes(raw, policy=approve.email.policy.default)
        def act(said):
            with patch.object(approve.triage, 'ask', lambda prompt: said):
                approve.triage.act(state, kept, ME, message, raw, [])
        state['mail'] = [{'ref': ref, 'label': 'reminder', 'subject': 's', 'body': 'b'}]
        act({'action': 'reply', 'reason': 'they ask which email', 'reply': 'This one.'})
        act({'action': 'form', 'reason': 'use our form', 'form_url': 'https://example.net/f'})
        self.assertEqual(kept['drafts'], {})
        self.assertEqual(['waiting for your yes' in state['to_read'][0], 'web form' in state['to_read'][1]], [True, True])
        state['mail'] = []
        act({'action': 'reply', 'reason': 'they ask which email', 'reply': 'This one.'})
        storage.save(state)
        approve.triage.save(kept)
        with patch.object(approve, 'replies_from', lambda *a: []):
            approve.daily()
            self.reply('no')
        self.assertEqual(approve.triage.load()['drafts'], {})

    def test_one_unreadable_mail_does_not_stop_the_mail_after_it(self):
        state = storage.load()
        next(iter(state['requests'].values())).update(state='sent', sent_at=approve.time.time())
        inbox = [b'From: privacy@alpha.example.com\nMessage-ID: <%d@x>\n\nHi' % i for i in (1, 2)]
        class Box:
            def __enter__(self): return self
            def __exit__(self, *a): return False
            def login(self, *a): pass
            def list(self): return 'OK', []
            def select(self, *a, **k): return 'OK', []
            def search(self, *a): return 'OK', [b'0 1']
            def fetch(self, number, what): return 'OK', [(b'', inbox[int(number)])]
        def act(state, kept, account, message, raw, notes):
            if '<1@x>' in message['Message-ID']:
                raise ValueError('bad')
            return True
        notes = []
        mailbox = [(ME, 'imap.example.com', {'user': ME}, 'x')]
        with patch.object(approve.triage, 'act', act), patch.object(approve.triage, 'mailboxes', lambda p: mailbox), \
                patch.object(approve.triage.inbound, 'reach', lambda *a: Box()):
            self.real_triage(state, notes, 'approver@example.org')
        self.assertEqual(approve.triage.load()['seen'], [ME + ' <2@x>'])
        self.assertIn('tried again', notes[0])

    def test_form_link_must_be_the_brokers_or_a_request_service(self):
        page = approve.webforms.form_page
        self.assertEqual(page('https://privacy.alpha.com/f', 'https://alpha.com/p'), 'https://privacy.alpha.com/f')
        self.assertEqual(page('https://alpha.com.evil.net/f', 'https://alpha.com/p'), '')

    def test_code_is_read_only_from_a_new_mail_of_that_site(self):
        import codes
        self.assertEqual(codes.code_in('Your verification code is: 482913. Request 12345678901'), '482913')
        self.assertEqual(codes.code_in('Ticket req-1234 received'), '')
        def mail(sender, when, code):
            return ('From: %s\nDate: %s\n\nYour code is %s' % (sender, __import__("email.utils").utils.formatdate(when), code)).encode()
        now = approve.time.time()
        inbox = [mail('a@alpha.example.com', now - 9000, '1111'), mail('a@example.net', now, '2222'), mail('a@alpha.example.com', now, '3333')]
        class Box:
            def list(self): return 'OK', []
            def select(self, *a, **k): return 'OK', []
            def search(self, *a): return 'OK', [b' '.join(str(i).encode() for i in range(len(inbox)))]
            def fetch(self, n, what): return 'OK', [(b'', inbox[int(n)])]
        self.assertEqual(codes.latest(Box(), ['alpha.example.com'], now - 60), '3333')
        inbox[:] = [('From: a@alpha.example.com\nDate: %s\n\nVerify: https://alpha.example.com/verify?t=1'
                     % __import__("email.utils").utils.formatdate(now)).encode()]
        self.assertEqual(codes.latest(Box(), ['alpha.example.com'], now - 60), 'https://alpha.example.com/verify?t=1')
        # A sister address may send a link to the site itself, but no code and no link elsewhere.
        when = __import__("email.utils").utils.formatdate(now)
        for body, got in (('Verify: https://example.com/verify?t=2', 'https://example.com/verify?t=2'),
                          ('Your code is 4444 https://example.net/verify', '')):
            inbox[:] = [('From: a@example.org\nDate: %s\n\n%s' % (when, body)).encode()]
            self.assertEqual(codes.latest(Box(), ['example.com'], now - 60), got)

    def test_only_the_approved_letter_is_sent_once(self):
        approve.daily()
        self.reply('no 1\n\n> yes')
        self.assertEqual(len(self.sent), 1)
        self.reply('yes')
        self.assertEqual(len(self.sent), 1)

    def test_changed_letter_is_not_sent(self):
        approve.daily()
        state = storage.load()
        next(iter(state['requests'].values()))['body'] += ' changed'
        storage.save(state)
        self.reply('yes')
        self.assertEqual(len(self.sent), 1)

    def test_unclear_answers_send_nothing(self):
        approve.daily()
        for text in ('yes but not the first', 'no 9', 'maybe', ''):
            self.assertIsNone(approve.answer(text, 2))
        self.reply('sure thing')
        self.assertEqual(self.sent, [])

    def test_claude_is_asked_only_about_unclear_checked_replies(self):
        with patch.object(approve, 'ask_claude', return_value='done') as asked:
            read = approve.with_claude(lambda *a, **k: 'unclear', [])
            self.assertEqual(read('text'), 'unclear')
            self.assertEqual(read('text', letter='l', company='c'), 'done')
        asked.assert_called_once()

    def test_only_mail_from_you_counts(self):
        def raw(sender, ident):
            return ('From: %s\r\nSubject: Re: [code abc]\r\nMessage-ID: <%s>\r\n\r\nyes\r\n' % (sender, ident)).encode()
        inbox = {b'1': raw('stranger@example.net', 'a'), b'2': raw(BOSS, 'b')}

        class Box:
            def __init__(self, *a, **k): pass
            def __enter__(self): return self
            def __exit__(self, *a): pass
            def login(self, *a): pass
            def list(self): return 'OK', []
            def select(self, *a, **k): return 'OK', []
            def search(self, *a): return 'OK', [b' '.join(inbox)]
            def fetch(self, number, what): return 'OK', [(b'', inbox[number])]

        profile = {'email': 'someone@gmail.com'}
        found = approve.replies_from(profile, BOSS, 'abc', connect=Box)
        self.assertEqual([(i, t.strip()) for i, t in found], [('<b>', 'yes')])


if __name__ == '__main__':
    unittest.main()
