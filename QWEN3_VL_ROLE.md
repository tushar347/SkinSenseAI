# Optional Qwen3-VL role

Use Qwen3-VL locally through Ollama for **qualitative inspection, structured descriptions, or UI/report language experiments**.
Do not treat its outputs as clinical ground-truth labels and do not use Ollama as the primary training framework for the six-class classifier.

Example local inference command:

```bash
ollama run qwen3-vl:4b
```

For an 8B model on stronger hardware:

```bash
ollama run qwen3-vl:8b
```

The supervised image classifier should be trained with PyTorch/timm using `scripts/train_skindisnet.py`.
