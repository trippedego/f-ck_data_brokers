# Unattended runs with email approval

`approve.py daily` reads broker replies, writes what is due and emails you the list.
`approve.py hourly` reads replies and emails you only if something new needs you; new first letters come once a day, up to 50.
`approve.py lists` (weekly) fetches the project's newest broker lists, data only. Code updates stay manual.
`approve.py check` reads your answer and sends exactly what you approved. Nothing goes to a broker without it.

The emails have buttons that write the reply for you, and a to-do list of forms with an "I did it" button.
Reply `yes`, `no 3` (hold number 3, send the rest) or `no`. A code expires after 7 days or when a newer list is sent.
A reply the tool cannot read is shown to Claude, with no tools, which only picks a category.

## Broker mail

`triage.py` has Claude, with no tools, read broker mail from both mailboxes. Answers it drafts wait for your `yes`; `no` deletes them.
What it cannot act on is listed for you to read.

## Web forms

`forms.py` uses Claude with a headless browser (Node and `@playwright/mcp` under `~/.local/opt`). It surveys new forms
without your details. Forms with no CAPTCHA, ID or account join the approval email, and are submitted after your `yes`
with only your name, one email, state and country. The rest are listed for you.

Forms are sent again after 180 days, and after the tool's reminder.
Approved forms are submitted once for each of your "other emails". To have confirmation links opened too, add
`export FDB_VERIFY_MAIL='you@example.com=apppassword;other@example.org=apppassword'` to the settings file. An app password
opens the whole mailbox. See `verify.py` for what it reads.

## Set up

1. Make a new Gmail address for this, turn on 2-Step Verification and create an app password.
2. `python3 fuck_data_brokers.py setup` with the new address as your email, and your real ones under "other emails".
3. Create the settings file, readable only by you. Edit it in an editor so the password stays out of shell history.

       install -d -m 700 ~/.fuck_data_brokers
       install -m 600 /dev/null ~/.fuck_data_brokers/env
       nano ~/.fuck_data_brokers/env

       export FDB_SMTP_PASS='your app password'
       export FDB_APPROVER='your-main-address@example.com'
       export PATH="$HOME/.local/bin:$PATH"   # wherever `which claude` points

4. Try it. `preview` sends no mail.

       . ~/.fuck_data_brokers/env
       python3 home/approve.py preview
       python3 home/approve.py daily     # emails you; reply from your phone
       python3 home/approve.py check

## Schedule (on the always-on machine only)

`crontab -e`, with the real path to this folder:

    0 9 * * *     . $HOME/.fuck_data_brokers/env && python3 /path/to/home/approve.py daily >> $HOME/.fuck_data_brokers/approve.log 2>&1
    0 8 * * 0     . $HOME/.fuck_data_brokers/env && python3 /path/to/home/approve.py lists >> $HOME/.fuck_data_brokers/approve.log 2>&1
    5 * * * *     . $HOME/.fuck_data_brokers/env && python3 /path/to/home/approve.py hourly >> $HOME/.fuck_data_brokers/approve.log 2>&1
    */15 * * * *  . $HOME/.fuck_data_brokers/env && python3 /path/to/home/approve.py check  >> $HOME/.fuck_data_brokers/approve.log 2>&1

`claude` must be signed in on that machine. On one with no browser, run `claude setup-token` and add
`export CLAUDE_CODE_OAUTH_TOKEN='...'` to the settings file.

When you move to that machine, copy the whole `~/.fuck_data_brokers` folder and stop running it on the old one,
or brokers get duplicate letters.
