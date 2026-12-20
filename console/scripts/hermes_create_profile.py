"""Create a Hermes profile for the Heartbeat Console fleet WITHOUT letting the running default
gateway hot-multiplex it (see docs/ORCHESTRATOR.md, "Why the profiles are standalone").

Background: on this host the default gateway booted standalone "only because one profile
exists". Per hermes-agent gateway/run_profile_reconcile.py::_multiplex_for_added_profile it
starts multiplexing IN PLACE — and writes `gateway.multiplex_profiles: true` into
~/.hermes/config.yaml — the moment a second non-standalone profile is published. Profiles that
carry `gateway.standalone: true` are excluded from that count
(hermes_cli/profiles.py::profiles_to_serve). `hermes profile create` publishes first and only
lets you edit afterwards, so this script runs Hermes' own create_profile() but writes the two
flags into the staging tree (finish_profile_layout hook) BEFORE the atomic publish rename, and
skips the control-socket poke to the host gateway.

Usage (Hermes 0.23.0 layout; the interpreter + site-packages come from `hermes --run-module site`):
  HPY=$(ls -d ~/.hermes/tools/python-3.14*/bin/python3 | head -1)
  SP=$(ls -d ~/.hermes/installs/*/environments/*/venv/lib/python3.14/site-packages | head -1)
  PYTHONPATH=~/.hermes/hermes-agent:$SP "$HPY" scripts/hermes_create_profile.py \
      <name> <clone_from|-> <soul.md> "<description>"

`clone_from` "-" clones the active (default) profile; messaging channels are always stripped
by Hermes (`--clone` semantics). Afterwards still: review the clone's .env, set toolsets,
install skills — see docs/ORCHESTRATOR.md for the exact steps used on 2026-11-06.
"""
import sys
from pathlib import Path

import hermes_cli.profiles as profiles
import hermes_cli.profiles_initialization as init_mod
from hermes_cli.config_backend import write_config_keys

if len(sys.argv) != 5:
    sys.exit(__doc__)
name, clone_from, soul_path, description = sys.argv[1:5]
clone_from = None if clone_from == "-" else clone_from
soul = Path(soul_path).read_text(encoding="utf-8")

_orig_finish = init_mod.finish_profile_layout


def _finish_then_flag(profile_dir: Path, **kwargs) -> None:
    _orig_finish(profile_dir, **kwargs)
    write_config_keys(profile_dir / "config.yaml", {
        "gateway.standalone": True,           # host gateway leaves this profile alone
        "kanban.dispatch_in_gateway": False,  # only the default gateway dispatches kanban cards
    })
    print(f"staging flags written: {profile_dir}")


init_mod.finish_profile_layout = _finish_then_flag
profiles._notify_multiplexer = lambda canon: print(f"(skipped multiplexer poke for {canon})")

path = profiles.create_profile(
    name=name, clone_from=clone_from, clone_config=True, no_alias=False,
    description=description, clone_channels=False, sync_imports=False, soul=soul,
)
print(f"created {path}")
collision = profiles.check_alias_collision(name)
if collision:
    print(f"alias NOT created: {collision}")
else:
    print(f"wrapper: {profiles.create_wrapper_script(name)}")
