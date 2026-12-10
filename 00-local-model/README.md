# 00-local-model

Thin OpenAI-compatible wrapper in front of LM Studio so every build talks to
one endpoint (`http://localhost:8000/v1`) and model swaps are config-only.

## Run
```bash
python3 serve.py              # uses config.yaml (currently qwen-big)
python3 serve.py --model helios-4b   # one-off override
```

## Swap models
Edit `config.yaml` → change the `model:` line → restart. That's it.
