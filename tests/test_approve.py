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
        routine = patch.object(tracker, 'routine', lambda state, *a, **k: {'forms_waiting': 0, 'complaints_ready': 0, 'notes': []})
        routine.start()
        self.addCleanup(routine.stop)
        for target, name, value in ((approve, 'mail', lambda p, to, subject, body: self.mailed.append((to, subject, body))),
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
        self.assertIn('Approve 2 letters', self.mailed[0][1])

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
        self.assertIn('Approve 1 letters', self.mailed[-1][1])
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
        self.assertIn(ref, self.mailed[-1][2])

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
