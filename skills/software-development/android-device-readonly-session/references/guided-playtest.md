# Guided playtest on his phone

Part of `android-device-readonly-session`. Use when the operator plays our own build on his phone while Hermes asks questions, captures evidence and records the findings: a first playtest, a feel check after a change, a save test. Rule numbers below are those of SKILL.md's "Own test builds" list.

Run it yourself, never through a subagent: a child cannot ask him anything (`clarify` is blocked for subagents).

## Before he starts

1. Land the build, run the project's checks, then export and install the dev build (`adb install -r`; incremental installs are rule 6). When the playtest gates a task's landing, export from a detached rehearsal merge instead: the integration head plus the task branch, merged as the landing script will merge them. The phone then runs the tree that lands, and one session also covers work that landed meanwhile.
2. Before the install, copy his save into the evidence folder (`exec-out run-as <pkg> cat files/<save>`) and compare its md5 after: an install keeps app data, so a changed save means something else wrote it.
3. Check that the phone is awake and unlocked (rule 4), and that our app is in front before each capture (rule 2).
4. Evidence goes in two places: screenshots in the git-ignored `captures/<date>-playtest/NN-<stage>.png`, and logs and save copies in the plan workspace's `task-N-evidence/`.
5. A measurement that runs alongside, such as our pid's CPU, runs as a bounded background loop with a fixed sample count that writes into the evidence folder. Keep the samples from before the phase under test: they are its baseline. Over Wi-Fi, capture our app's log (the frame log) with `scripts/uid_logcat_poll.sh` (SKILL.md rule 12), started before he opens the app.
6. Keep his own list short. Build the session's checklist from the plan's device-test items (a closing review's prep compiles them: `subagent-driven-development`, `references/final-review.md`), and sort each item by who can see it. What a screenshot or a save read shows (the boot screen, a fit, a colour per theme, a figure on screen) you check yourself at the install. What needs his hands or his feel (a fling, a tap with drift) is his list. What needs only his eyes or ears and has no step to run (a sound, a motion) goes last, as a short optional block. Every figure a line tells him to expect comes from a probe on his own save, never from plan prose: plan texts written at different times can name figures several times apart for the same thing.

## Dev saves for device checks

Some checks need a state his game cannot reach during the session: a late-game screen, the longest offline cap, figures past 1e15. Make dev saves for them before the session (a child can), and put them in place at the install, after step 2's backup and before any reset.

1. In the brief, map each checklist row the saves serve to the fields that make its check possible. A row that needs a live control (an enabled BUY, a toggle that still buys) needs a state where that control is live, not only a screen that shows it. A row the brief only names ("read R2-9") goes unserved.
2. Write each save with the game's own state and save code at the build's HEAD, played into being through its rules, never as hand-typed JSON. Check each one headless, one engine run per check, in fresh XDG folders:
   - it loads through the game's own load path, and the rows' fields read back;
   - a re-save writes the same bytes. Write the made save as the decode of its encode (`godot-headless-ci`, engine semantics, "JSON: long decimals lose digits in the parse");
   - the main scene at the phone's resolution shows each row's text, and the check output prints it. State any geometry the checklist gives as the measured distance between the two controls' global rects, never as a spacer constant: the container's separation adds to it (a 24 px spacer sat 32 px from its neighbour);
   - its first launch. Stamp the save in the past, so that this launch pays the whole offline cap. It is then the longest catch-up, so time it there and read the frame log of that launch.
3. Give the runner the HEAD as an argument, and have it refuse a worktree at another commit. You can then re-make and re-check the saves at the build's final HEAD, and compare their sha256 with the first run's. Keep the scripts and outputs in the plan workspace, not in scratch.
4. Put each save in place as the save file alone, with no backup beside it. A game that falls back to its backup on a failed decode would load his real game instead, and its first save would set the dev save aside.
5. Write into the install step any action that spoils a save for the rest of the session, such as a prestige on a save held at a value's bound.

## Each stage

1. Note the stage's start time from a visible `date`, so the logs can be split by stage afterwards. Then take a screenshot of the screen he is on, and look at it before you ask.
2. Ask two to four independent questions in one clarify form, with choices he can observe ("Yes, clearly", "Faint", "No sound"). The form labels the first choice (Recommended), which leads a tester, so on a feel or judgment question put the neutral answer first ("Couldn't tell") or leave the question open. Keep the free-text row: his own words carry the sharpest findings.
3. Write each answer verbatim into the playtest notes in the turn it arrives. A clarify answer is a tool output, which compaction prunes, so an answer kept only in chat is lost to the next session.
4. Before you explain anything he reports ("I can't go any further", "it took my credits"), read the state behind it: the save (`adb shell run-as <pkg> cat files/<save file>`, copied into the evidence folder at each checkpoint), the code rule that applies, and logcat for our pid. The save and the code tell a bug apart from a rule the screen never showed him.
5. When our process disappears, read `adb shell dumpsys activity exit-info <pkg>` before you call it a crash. A crash record says CRASH or CRASH_NATIVE; SIGNALED with status 9 is a SIGKILL from outside the app. Quote the record's description rather than guess who sent it.

## A fresh start (his request)

His ask to reset his game is the go for that change; keep it reversible.

1. Our app must be stopped: `pidof <pkg>` prints nothing, and `mCurrentFocus` names another app. A running app writes its in-memory game back over the reset. An `install -r` has already stopped it; otherwise ask him to press back.
2. Copy the save and its backup into the evidence folder, and inside the app's files under a name the game never reads (`run-as <pkg> cp files/save.json files/keep-<date>-<state>-save.json`). Compare the md5s.
3. Remove the save and its backup (`run-as <pkg> rm files/save.json files/save.json.bak`), then list `files/`.
4. Keep the store's entitlement record (a test store's account file): purchases outlive a lost save, as they do on Play. Read the build's code for how they come back (a Restore button, a restore at boot), tell him, and name any paid feature a later stage needs. Order the stages so the free start comes first.
5. To bring the old game back: with the app stopped, `run-as <pkg> cp files/keep-<date>-<state>-save.json files/save.json`.

## A destructive save test (corrupt-save quarantine)

Only with his explicit go for this session (rule 10).

1. Ask him to press back, so the app saves and exits. Confirm `adb shell pidof <pkg>` prints nothing: a running app writes its save again as it exits, over the file you planted.
2. Copy the save inside the app's own files (`run-as <pkg> cp files/<save> files/<save>.keep`) and note its md5 (`run-as <pkg> md5sum files/<save>`).
3. Overwrite the save and its backup with text that is not a save (`run-as <pkg> sh -c '...'` for the redirect).
4. He launches the app. Ask what he sees: a fresh game is the pass. List the files (`run-as <pkg> ls files/`) to see the quarantine renames, and read our pid's log for the quarantine lines.
5. He presses back again. Restore the keep copy over the save, compare its md5 with step 2, and ask him to confirm his game is back before he plays on.

## After

1. Write up the playtest in the project's docs: his answers verbatim, each finding numbered with its evidence path, and the measurements. Report a frame log per stage (windows, worst-frame range, median, how many windows went over budget), and treat the first window after a launch or a resume on its own, since it carries the launch or resume itself. Screenshots stay out of git.
2. Keep his final save as a test fixture: it is a real player's state, and a test that loads it pins save compatibility.
3. Ask his calls on the findings in one clarify (what to fix now, what waits, any budget question), and record them. Then patch the plan with a task for them before you cut its brief (`subagent-driven-development`, `references/cannot-verify.md`).
4. Leave our build installed and the phone as you found it. List anything only he can do, such as removing a release-signed build before a store install (rule 11).
