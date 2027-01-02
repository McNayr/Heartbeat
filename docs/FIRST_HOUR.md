# Your first hour with Heartbeat

By the end of this hour you will have:

- made one small real thing with an AI agent,
- watched the agent build it,
- seen your project on the Console's **Today** page,
- closed out, and
- know how to come back tomorrow.

Heartbeat must already be set up ([README](../README.md), "Get started").
If it is not, start there first.

You do not need to understand the code. You need to read what the agent
says and decide what to keep.

## Before you start

Pick something small that you can see in a browser in about 20 minutes:

- a one-page recipe card,
- a flyer for a club or a yard sale,
- a list of your favourite books with one line each.

Anything bigger can wait until tomorrow.

If Hermes, Herdr or Obsidian is already on your Windows computer, keep it. You
do not need to install anything else for this hour. On Windows, `hb doctor`
shows those as `skip`: Hermes and Herdr say "Windows has ...", and the vault
brain says "Obsidian is on Windows."; that is expected.

## 1. Open Heartbeat (5 minutes)

Open a terminal (on Windows, the Ubuntu window) and type:

```bash
hb
```

You should see a line saying Heartbeat is open, then a question about which
project to work on. With no projects yet, it asks whether to register one.

If you see `hb: command not found`, open a new terminal (on Windows, the Ubuntu
window: click Start, type Ubuntu, and press Enter) and try again. Still
stuck? Run `~/Projects/Heartbeat/scripts/doctor.sh`; it names each missing
piece. (`hb doctor` cannot run until `hb` is found.)

## 2. Tell it about your project (5 minutes)

Say it in plain words, as you would to a friend:

> "I want a one-page recipe card for my lemon cake: ingredients, steps, and
> a note on how long it bakes."

The agent registers the project and proposes two or three steps. If the plan
looks right, answer:

> "Start with step 1."

If it asks a question you do not understand, say so: "I don't follow, can you
say it more simply?"

## 3. Watch it work (about 20 minutes)

The agent writes files and opens the page in your browser. You will see a lot
of text scroll past. That is normal.

Watch for three things:

- **Questions that ask permission.** Read them. Answer yes to building and
  showing the page. Say no to anything you do not understand, such as
  deleting a file, installing software, spending money, or putting something
  online. Ask what it is for first.
- **Plain-word updates.** The agent should say what it changed and which
  file it changed. If it does not, ask: "What did you just change?"
- **Errors.** A red line is not the end. Copy it and ask the agent: "That
  failed. What went wrong, and what do you suggest?"

When the page appears in your browser, look at it. Ask for one change you
want, such as a bigger title or a shorter list. Then stop. One change is
enough for this hour.

## 4. See it on Today (5 minutes)

Open the Console in your browser:

**http://127.0.0.1:8787**

If the page does not load, open a second terminal window (on Windows, a second Ubuntu window) and type `hb console`.
It starts the Console if it is not running, and opens it in your browser.

If it says `Console: not set up yet`, the Console was never built on this computer.
Run this once, which takes a few minutes, then type `hb console` again:

```bash
~/Projects/Heartbeat/scripts/console_update.sh --build
```

If it ends with an error, copy everything it printed to your agent. Ask it: "Read the log it names, if any, and fix it."

It opens on **Today**, the home page. It shows what needs you, who is working,
what got done, and what is next. Your recipe card should appear there, with
its next step.

If it does not appear, ask the agent: "Why isn't my project on Today?" The
Console's other pages are listed in
[console/README.md](../console/README.md).

## 5. Close out (5 minutes)

Tell the agent:

> "Close out."

It writes down what was done and what comes next, then saves its files. You
should see a short line saying it is saved, with the next step.

## 6. Come back tomorrow (2 minutes)

Tomorrow, open a terminal (on Windows, the Ubuntu window) and type:

```bash
hb
```

The agent lists your projects with the next step for each. Type the number of
your project, and it picks up where you stopped. You do not have to remember
anything: the files do.

## Your first hour, checked off

- [ ] A small project exists, and I can open it in a browser.
- [ ] I watched the agent work and asked at least one question.
- [ ] Today on the Console shows my project and its next step.
- [ ] I said "close out" and saw the saved line.
- [ ] Tomorrow, `hb` lists my project.

If a box is not ticked, that is worth a report. See
[CONTRIBUTING.md](../CONTRIBUTING.md#report-a-problem).
