# Autonomy

Last updated: 2026-12-20

How far agents may go without asking. Adjust it to taste with
[templates/AUTONOMY_PROFILE_TEMPLATE.md](./templates/AUTONOMY_PROFILE_TEMPLATE.md);
a project brief may set a stricter level for its own project.

## Default Level

Agents may read, plan, edit files inside the project and Heartbeat, run local
tests, and commit their own files.

## Hard Gates (always ask first)

- deleting data, or any file outside the project;
- anything remote or in production: servers, deploys, DNS, publishing, pushes
  to shared or public repositories;
- accounts, identity, passwords, keys and two-factor codes;
- spending money or any other financial action;
- system changes: sudo, package installs, services.

When a gate is hit, ask one plain question and wait. A timed-out question
counts as a no.
