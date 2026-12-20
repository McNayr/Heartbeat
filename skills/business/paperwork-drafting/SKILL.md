---
name: paperwork-drafting
description: "Use when drafting filings, letters, guides. Operator signs."
version: 1.0.0
author: Hermes Agent
license: MIT
metadata:
  hermes:
    tags: [paperwork, permits, filings, applications, letters, small-business]
    related_skills: [obsidian-operator-qa, grounded-citations, docx]
---

# Paperwork Drafting

Drafts of agency filings, permit applications, form attachments (a memorial explicativo, a project description) and formal letters to agencies, landlords or owners. The operator and team review them, then the operator signs and submits. Hermes researches and drafts. It never files, signs, pays or sends anything, and it gives no legal or tax advice. The project's autonomy profile and per-form checklist template, if it has them, come first. This skill covers the narrative documents around the form fields.

## When to Use

- A form needs a narrative attachment: a memorial explicativo, a project description, a cover letter.
- A formal letter to an agency, a landlord or a property owner, or an email to a maker or supplier that the operator sends.
- An application text the operator will submit.
- A guide for an application the operator makes in person, by phone or online (a registry card, putting utility accounts in their name), plus what Hermes can do of it.
- Not for marketing copy (`copywriting`) or partner agreements (`co-founder-agreement`).

## Procedure

1. **Gather the inputs and read each one whole**, never through a truncating display:
   - the agency's requirement list or form fields (the project checklist or the form itself);
   - the operator's answers (harvest them first with `obsidian-operator-qa` when they live in Obsidian);
   - research notes with their sources;
   - entity records;
   - every contract that governs the place or activity you will describe (lease, concession, permit conditions).
2. **Read the governing contracts before writing about premises, structures, hours, access, insurance or utilities.** First make sure it is the right contract: personal folders hold partners' papers too, so check that the parties include the person you are helping (this project tags the operator's own files `(operator)`), and look at the signature page rendered as an image (`pdftoppm -r 60 -f N -l N -png <pdf> sig`), since text extraction can't show signatures. Then run `grep -n -i -E 'purpose|use of|alter|structur|access|hour|noise|electric|utilit|insur|assign|renew|notar|servicio|luz|agua|contador|seguro|estructur|acceso|horario|ruido|cesi|renov|fianza|dep[oó]sito' <contract text>`: Lakeside contracts are usually in Spanish, which the English terms alone miss. Read every matching clause whole. A filing must not promise what the contract forbids. Contracts also often carry requirements the team has missed, such as insurance minimums, additional insureds, or approvals needed before building.
3. **Write the draft in the project's untracked drafts folder** next to the form's category (e.g. `documents/<category>/drafts/<doc>.md`), and confirm it is ignored with `git check-ignore -q <path>`. Start from `templates/memorial-explicativo.md` when the agency wants a project memorial.
4. **Shape the file:**
   1. A header saying DRAFT, with the date, "not legal advice", and that the operator files and signs.
   2. Notes for the team, in the language the team works in:
      - what the document is;
      - what it was built from, with note and question numbers and clause numbers;
      - the placeholder legend;
      - a numbered list of decisions and checks to settle before filing, one line of why each.
   3. The document itself, in the agency's language and a formal register, in short sections. List the attachments in the agency's own words, so the draft doubles as the filing checklist.
   4. Short versions for any form boxes the same facts feed (a "brief description" field).
5. **Mark every open point inline with a greppable placeholder**, using the document language's words: `[CONFIRMAR: …]` for a fact someone must check, `[DECISIÓN: …]` for a legal, money or ownership choice the team makes, and `[PROPUESTA]` for a Hermes suggestion they can keep, change or drop.
6. **Record the outcomes:**
   - the checklist rows (status plus a note);
   - facts learned from contracts, in the project's source-of-truth docs (roles, not names);
   - open decisions, under the matching item on the next meeting's agenda;
   - the task card, ticked with its done date;
   - the chronology.
7. **Reply with:** where the draft is, what it needs from the team, and what you changed on purpose.

## Rules

- **Who files is a decision.** When the proponent or member list is unsettled or differs from the entity records, describe people by role and leave names and legal relationships as `[DECISIÓN]`. Never assert a membership the records do not show.
- **Contradictory answers become a `[DECISIÓN]`, never a pick.** For example, "the kiosk we are getting" against "not sure about the kiosk".
- **Frame for the reviewing authority's mission.** A conservation authority should hear that riders keep to public roads and off beaches, dunes and protected areas, not that the product reaches places jeeps can't. Say in the team notes what you softened and why, so the team can overrule it.
- **Practices the operator has not committed to stay tagged `[PROPUESTA]` or `[CONFIRMAR]`, never stated as fact.** This covers safety rules, charging practice, waste destinations and hours.
- **No personal names, ID numbers or home addresses until the signer is decided.** Business contacts (business email, PO box, premises address) are fine.

## Minimal Work for the Operator

The operator's standing preference: Hermes does everything that needs no input from them, so their part shrinks to reviewing, signing, sending and showing up.

- **Turn each operator task into a ready artifact:** a letter to sign, an email to paste, a sheet to carry. Append its link to the operator's existing board card instead of adding a second card, and tick Hermes' own drafting card with its ✅ date.
- **One counterparty, one conversation.** Collect every open ask to the same person or office from the board, the agenda and the contract: renewal, notarized copy, property or catastro number, written approval for structures, the name on the insurance certificate, access hours, local rules. Put them in one talking-points table (topic / what to ask / why, with links) plus a say/means phrase table in their language, with the formal letter attached, so one visit settles all of it.
- **Notices with a deadline** (lease renewals, written requests due by a date): end the letter with `Received by: ____  Date: ____` for the counterparty to sign on our copy, and ask the operator to photograph the signed copy into the note. That is the proof the notice was given in time. Hand it over early; waiting for the deadline gains nothing.
- **Emails the operator sends** (makers, suppliers, brokers):
  - Take To and Cc from the counterparty's live contact or warranty page (grep the fetched HTML for addresses), never from a helper's draft alone.
  - Add a `mailto:` link that fills in the address and the percent-encoded subject. The body stays a pasteable blockquote, with open facts as `[CONFIRM: …]` and the signature blank.
  - Add a "Before you send" box. Say who should send it: a warranty that covers only the initial purchaser means the buyer sends it, from the purchase email, with the order numbers. Say what the email puts on record, such as telling a maker the products are rented out when its warranty is silent on rentals; that is the team's call.
  - Re-read on the live page any of their terms the email quotes back (warranty length, cycle counts, clauses).
  - Ask for the manual or spec sheet as a PDF, so nobody has to photograph paper copies.
  - End with a "Replies" section where answers get pasted, for Hermes to fold into the notes.
- **Fixes to the team's own website** (pages that contradict each other, unsupported claims, wording that clashes with a filing): one note listing, for each fix, the page URL, the exact current text, paste-ready replacement text, and why, with its source. Group the fixes: can go live now / after a team decision (text ready for each option) / optional. Flag any site claim that contradicts a filing, such as an off-road boast against a memorial promising riders stay on roads. Machine-check every quoted current text against the fetched text of all the pages (normalize Unicode, curly quotes and whitespace), so the editor's find-and-replace hits.
- **Close a long run with an in-person-only list:** only what needs the operator's presence, signature, voice or money, each item pointing to its ready artifact.
- **"How much can you do?"** Research the real channels first (online portal, phone line, office, and which of them take a first-time customer), because they decide the split. Then answer in three groups: done now (artifacts with their paths), together at the laptop (Hermes drives the browser; the operator types login codes, approves each upload of their own documents, and pays), and only the operator (phone calls, visits, SSN, signatures).

## Operator Form Guides (In-Person Filings)

When the operator files a form in person in a language they read poorly (a municipal registry card, a residency form), the deliverable is a guide the operator carries on the phone, not a filled form.

- Put it where the operator works (for an Obsidian vault, `Paperwork/<Agency>/<Topic>.md`), with the blank form beside it. Leave every personal value blank: synced notes never hold IDs, birth dates or home addresses.
- Open with a short callout: the steps in order, the deadline, and the stakes in money or time, so the operator sees why it matters.
- Add a "bring" table: document, have it?, notes. Tell the operator to bring originals plus one copy whenever the form certifies that copies are true.
- Map the fields in a table: form wording, meaning, what to write. Write "ask the clerk" where the honest answer depends on the operator's situation.
- Translate in full every statement the operator signs under oath or penalty of perjury. Never draft a statement, or a third-party letter, that says more than is true; a landlord letter states the lease and the move-in date, not a residence that hasn't started.
- Give phrases for the counter in a two-column table (say / means), including the questions to ask (fee, validity, processing time, any substitute document).
- Cover the follow-on registrations the first one unlocks (for example, a ferry registry that needs the municipal certificate), each with its own board card and due date.
- Render-check the guide offscreen before writing it to the live vault (the render check in the `obsidian-control` skill).
- When the operator asks Hermes to fill the form itself and it is only a scan, make a fillable copy instead of collecting personal details: `references/fillable-pdf-from-scan.md`.

## Operator Autofill Profile

When the operator wants Hermes to keep their details for future forms:

- Keep them in one private, git-ignored file in the project's personal-documents folder (here `documents/personal/operator-profile.md`, mode 600), as `key: value` lines with comments. Never put them in Hermes memory (sent with every conversation), a synced or shared vault, or tracked docs. Add an explicit exception line to that folder's README and a DECISIONS entry.
- Create the template with blank values, and let the operator fill it, or paste the values in chat, which Hermes writes into the file. The template says what to leave out: SSN, license and bank numbers, which the operator types by hand.
- Read it only to fill a form the operator asked for. Write filled copies only to `documents/<category>/drafts/`. Never echo the values in chat; report which fields were filled, not what they contain.
- Review-and-sign (the operator's standing preference: "just review the paper work and sign it"): deliver each form complete. Pre-fill a sworn answer only from a fact the operator has stated (cite where, in the code), and list every sworn item in an English review checklist that the tool prints and the vault guide repeats. Leave signatures and signing dates blank. The operator reviews, signs, dates and files; Hermes never signs, dates, files or pays.
- If the operator's details file is empty, say so and ask for the details (they may paste them in chat; write them into the file and never echo them back). Don't hand over a half-filled "filled" copy.
- Address fields: use what the operator decided (for example, the leased home that matches the attached lease) and add a counter phrase for the clerk when the situation is unusual (living in temporary lodging until move-in).
- Finding an address the operator doesn't know: read the lease first, in place, printing only address-like lines (the form's address must match the attached lease; Cove homes are often "sector X #N" with no street). Reverse geocoding from coordinates is a fallback or a cross-check only. Show the found value to the operator once, with its source, so they can confirm it.
- Profile layout: bare `key: value` answer lines, with the hints in a list below them. Never put hints inline after the colon: in a WYSIWYG editor (Typora collapses the spaces) the operator types inside or after the hint, where the parser can't see it.
- Before filling, check the profile with a masked view. For each key, show filled or empty. For text that is in the wrong place, show only its shape (digits to 9, letters to a/A), located by diffing the line against the template line. Move misplaced values with code; never print them.
- If the operator has the file open in an editor (`pgrep -af <file>`), write it in place (same inode, keeps mode 600) only after confirming the mtime hasn't changed since you read it. Then tell the operator to reload.
- Sharing a filled form is the operator's call, since it's their data. When they ask, copy it into the vault folder their partners share (check Relay's `sharedFolders[].path` and `sync.pdfs`). Repoint the guide's link, say in the guide what the copy shows and who receives it, and re-copy it after every rebuild. Before any ID copy (license, passport) goes in, ask first, even when it sits inside a bundle like the print file.

## Research Hygiene

- Cite only pages actually opened. A search snippet is a lead: open the page (the browser often gets past a social-media login wall for public posts) before citing it, or leave the fact out.
- An agency or operator website can lag behind an executive order or a newer regulation. Check the dates and say which one wins.
