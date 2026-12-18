# Model Training

The preserved manifests remain the source of truth. Run `python scripts/validate_manifests.py` before training. The new command is:

```powershell
python -m ai.training.train --config config/training_config.json --data training_data --root . --out ai/models/experimental-v1
```

It validates that augmentations remain in train and class folders match `config/class_map.json`, uses deterministic seeds, supports EfficientNet-B0/ResNet50/ConvNeXt-Tiny, applies weighted cross-entropy, early stopping, resume/last checkpoints, a learning-rate scheduler, ECE, confusion/training plots, and writes multi-metric artifacts. A real run requires the raw dataset materialized by `scripts/materialize_skindisnet.py` and the research dependencies in `requirements.txt`.

No metrics are fabricated when the command has not run.
