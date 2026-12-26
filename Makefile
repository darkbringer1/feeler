.PHONY: setup train train-proc eval smoke clean

setup:
	uv sync --python 3.12
	uv run playwright install chromium

smoke:
	uv run python -m rattle.eval --app shop --episodes 3 --steps 40 --baselines-only

train:
	uv run python -m rattle.train --app shop --episodes 200 --steps 60 --save checkpoints/rattle_ppo.pt

train-proc:
	uv run python -m rattle.train --app procedural --episodes 300 --steps 60 --batch-episodes 10 --save checkpoints/rattle_proc_ppo.pt

eval:
	uv run python -m rattle.eval --checkpoint checkpoints/rattle_proc_ppo.pt --episodes 10 --steps 60

clean:
	rm -rf checkpoints runs __pycache__ rattle/__pycache__
