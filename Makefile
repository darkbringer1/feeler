.PHONY: setup test train train-proc eval eval-macos smoke clean

setup:
	uv sync --python 3.12 --group dev
	uv run playwright install chromium

test:
	uv run pytest -v

smoke:
	uv run python -m feeler.eval --app shop --episodes 3 --steps 40 --baselines-only

train:
	uv run python -m feeler.train --app shop --episodes 200 --steps 60 --save checkpoints/feeler_ppo.pt

train-proc:
	uv run python -m feeler.train --app procedural --episodes 700 --steps 60 --batch-episodes 10 --save checkpoints/feeler_proc_ppo.pt

eval:
	uv run python -m feeler.eval --app all --checkpoint checkpoints/feeler_proc_ppo.pt --episodes 10 --steps 60

eval-macos:
	uv run python -m feeler.scan_macos --benchmark --episodes 6 --steps 45

clean:
	rm -rf checkpoints runs native/bin __pycache__ feeler/__pycache__ tests/__pycache__ .pytest_cache
