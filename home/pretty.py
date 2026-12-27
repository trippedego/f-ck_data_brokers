"""One description of an email, rendered as plain text and as phone-friendly HTML.

Blocks: ('h', heading), ('p', text), ('quote', text), ('buttons', [button]), ('card', title, text, [button]).
A button is (label, href) or (label, href, colour). Everything is escaped, and only web and mail links become links.
"""

import html
from urllib.parse import quote

GREEN, RED, BLUE, GREY = '#1a7f37', '#b42318', '#1d4ed8', '#4b5563'


def reply_link(to, subject, body):
    """Opens your mail app with the answer already written."""
    return 'mailto:%s?subject=%s&body=%s' % (quote(to, safe='@'), quote(subject), quote(body))


def linked(href):
    return href.lower().startswith(('https://', 'http://', 'mailto:'))


def button(label, href, colour=BLUE):
    if not linked(href):
        return html.escape(label + ': ' + href)
    return ('<a href="%s" style="display:inline-block;background:%s;color:#fff;text-decoration:none;font-weight:600;'
            'padding:11px 18px;border-radius:8px;margin:4px 8px 4px 0">%s</a>' % (html.escape(href), colour, html.escape(label)))


def words(text):
    return html.escape(text).replace('\n', '<br>')


def render(blocks):
    text, page = [], []
    for kind, *parts in blocks:
        if kind == 'h':
            text += ['', parts[0].upper()]
            page.append('<h2 style="font-size:18px;margin:24px 0 8px">%s</h2>' % words(parts[0]))
        elif kind == 'p':
            text += [parts[0]]
            page.append('<p style="margin:8px 0">%s</p>' % words(parts[0]))
        elif kind == 'quote':
            text += ['', parts[0]]
            page.append('<div style="background:#f3f4f6;border-radius:8px;padding:12px;font-size:13px;color:#374151;margin:8px 0">%s</div>' % words(parts[0]))
        elif kind == 'buttons':
            text += [b[0] + ': ' + b[1] for b in parts[0] if not b[1].startswith('mailto:')]
            page.append('<div style="margin:12px 0">%s</div>' % ''.join(button(*b) for b in parts[0]))
        elif kind == 'card':
            title, detail, buttons = parts
            text += [' - '.join(p for p in (title, detail) if p)] + ['  ' + b[1] for b in buttons if not b[1].startswith('mailto:')]
            page.append('<div style="border:1px solid #e5e7eb;border-radius:10px;padding:12px;margin:8px 0"><b>%s</b>'
                        '<div style="font-size:13px;color:#6b7280;margin:2px 0 4px">%s</div>%s</div>'
                        % (words(title), words(detail), ''.join(button(*b) for b in buttons)))
    return ('\n'.join(text).strip(),
            '<!doctype html><html><body style="margin:0;padding:16px;font-family:-apple-system,Segoe UI,Roboto,Arial,sans-serif;'
            'font-size:15px;line-height:1.45;color:#111827;background:#fff"><div style="max-width:600px;margin:auto">%s</div></body></html>' % ''.join(page))
