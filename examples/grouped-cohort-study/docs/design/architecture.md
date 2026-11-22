# Architecture

## architecture-reproducible-pipeline

Keep the example runner in one dependency-free Python module (`src/pipeline.py`)
with clear entry points for stage checks (`--check <stage>`) and deterministic
experiment evaluation (`--run baseline|candidate`).

Standard library primitives avoid hidden solver state and make every step
easy to inspect in design diffs.

Check `python3 src/pipeline.py --check architecture` verifies all pipeline stages
compose without external runtime dependencies.
