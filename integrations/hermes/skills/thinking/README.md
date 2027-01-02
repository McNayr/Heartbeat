# Thinking skills (adapted from LifeOS)

Eight prompt-only skills for Hermes, adapted from LifeOS v10.0.311.1 (MIT). None
needs a key, an account, a hook, or a LifeOS tool. They are not tried on real
work yet: read each one, then try it on a small task before you rely on it.

| Skill | Use it for | LifeOS source |
| --- | --- | --- |
| [first-principles](./first-principles/SKILL.md) | Separating real limits from inherited ones, then rebuilding | FirstPrinciples |
| [systems-thinking](./systems-thinking/SKILL.md) | Recurring problems: loops, archetypes, leverage points | SystemsThinking |
| [iterative-depth](./iterative-depth/SKILL.md) | Hidden requirements, seen through several lenses | IterativeDepth |
| [aperture-oscillation](./aperture-oscillation/SKILL.md) | One question at component and system scope | ApertureOscillation |
| [novelty](./novelty/SKILL.md) | New, testable explanations for something unexplained | Novelty |
| [superior](./superior/SKILL.md) | How a far smarter mind would do a big task | Superior |
| [bias-check](./bias-check/SKILL.md) | Auditing a study or article for bias | BiasCheck |
| [simplify](./simplify/SKILL.md) | Making a file, tool or repo smaller without breaking it | Simplify |

## Install

From the kit root, run:

```bash
bash integrations/hermes/install_thinking_skills.sh
```

It copies the whole folder, the license included, to `~/.hermes/skills/thinking`,
the default Hermes profile. `--check` only reports whether the copy is there and
current. A copy that already exists and differs from this kit stays as it is;
`--force` replaces it, and the old copy is moved to
`~/.local/state/heartbeat-kit/skill-backups/`, not deleted.

Then start a new Hermes session and check one with
`skill_view(name='first-principles')`.

Other Hermes profiles keep their own skills folder. To install into one, set
`HERMES_THINKING_SKILLS_DEST` to that profile's `skills/thinking` folder and run
the installer again. To undo, move `~/.hermes/skills/thinking` out of the skills
tree.

## License

These skills are adapted from LifeOS, which is MIT licensed. The license and its
copyright notice are in [LICENSE-LifeOS.txt](./LICENSE-LifeOS.txt). The notice
must stay with any copy of these skills, so the installer copies that file with
them.

## What changed in the port

- Names are kebab-case; `Intents/` and the root reference files are now in
  `references/`.
- Removed: Claude Code and LifeOS user paths, preference overrides, LifeOS
  hooks, tools, and calls to other LifeOS skills.
- "ISC/ISA criteria" became plain acceptance criteria. "The principal" became
  the operator.
- Parallel or blind passes use Hermes `delegate_task`. Page reads use the
  terminal or the web tools.
- Simplify keeps its records in the project's own plans folder.
- Long templates were tightened. The rules, tests and classifications were kept.

## The `evals:` field

Each skill's frontmatter has one quoted `evals:` line: what verifies the skill,
and what would prove it wrong. These are checks for a person or a reviewing
agent; no automated suite runs them.
