# Agent guidance

Loaded in every session, so every line costs tokens each time. Add a line only for something an agent cannot find in the
code and would get wrong without it. Standing rules go in `CONVENTIONS.md`.

- Read `CONVENTIONS.md` before you plan, change or review anything here.
- The files under `skills/` and `shared-guidance/` are the product: instructions other agents follow in any project and
  any language. Edit them as carefully as code.
- Run skills from the installed plugin, never from this checkout. A merged change takes effect only once the new
  version is installed.
- Raise `version` in the plugin's `.claude-plugin/plugin.json` in every pull request that changes the plugin; installs
  are kept per version.
- Notes, plans and to-do lists go in `.ai-scratchpad/`. Never commit them.
- Run the tests with `python -m pytest -q -n auto -p no:cacheprovider plugins/phased-delivery/tests`.
