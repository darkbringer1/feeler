.PHONY: setup test train train-proc eval eval-macos smoke clean

setup:
	uv sync --python 3.12 --group dev
	uv run playwright install chromium

test:
	uv run pytest -v

smoke:
	uv run python -m rattle.eval --app shop --episodes 3 --steps 40 --baselines-only

train:
	uv run python -m rattle.train --app shop --episodes 200 --steps 60 --save checkpoints/rattle_ppo.pt

train-proc:
	uv run python -m rattle.train --app procedural --episodes 600 --steps 60 --batch-episodes 10 --save checkpoints/rattle_proc_ppo.pt

eval:
	uv run python -m rattle.eval --app all --checkpoint checkpoints/rattle_proc_ppo.pt --episodes 10 --steps 60

eval-macos:
	uv run python -m rattle.scan_macos --benchmark --episodes 6 --steps 45

clean:
	rm -rf checkpoints runs native/bin __pycache__ rattle/__pycache__ tests/__pycache__ .pytest_cache
