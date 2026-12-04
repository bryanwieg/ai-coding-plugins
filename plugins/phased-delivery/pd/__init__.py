"""The phased-delivery package: the phase driver, stage gate and planning tools as one layered package.

Layers, lowest first; a module imports only from its own layer or lower ones:
  data      plan, phase, stage, record and review files: load, validate, save
  rules     every decision as a pure function of state (no files, processes or clock)
  measure   the measurer, self-contained; same layer as rules
  effects   adapters for processes, clock, git, model calls and usage, with fakes
  render    Markdown and report text
  services  use cases composing rules over data through effects
  cli       argument parsing and exit codes, one module per command

Commands, with PYTHONPATH set to this plugin directory:
  python3 -m pd.cli.run_phase PHASE_DIR ...
  python3 -m pd.cli.build_check SUBCOMMAND PHASE_DIR ...
  python3 -m pd.cli.plan_check PLAN_DIR ...
  python3 -m pd.cli.plan_mode sketch|locate|score|rescore ...
The driver gets the packet, the pack, the relocation, the rendering and the phase check from
pd in-process; no pd module imports an old script.

Tests live in tests/pd/; pytest.ini puts this plugin directory on the path, so
`python3 -m pytest plugins/phased-delivery/tests/pd` runs them from the repository root.
tests/pd/test_layers.py enforces the layer order.

Until the cutover the skills still run the old scripts in scripts/, and the old tests keep
running against them; the pd planning commands match their stdout and
exit codes on the same input.
"""
