"""Manifest-aware SkinDisNet training entry point.

This module requires the research dependencies listed in requirements.txt. It does
not run when the web server starts and never changes the preserved manifests.
"""

import argparse
import csv
import json
import random
import time
from datetime import datetime, timezone
from pathlib import Path

from ai.evaluation.report import build_eval_report
from ai.inference.preprocessing import IMAGENET_NORMALIZE, build_eval_transform, build_train_transform


def set_seed(seed: int) -> None:
    random.seed(seed)
    try:
        import numpy as np
        import torch

        np.random.seed(seed)
        torch.manual_seed(seed)
        torch.cuda.manual_seed_all(seed)
        torch.backends.cudnn.deterministic = True
        torch.backends.cudnn.benchmark = False
    except ImportError:
        pass


def validate_manifest_boundaries(root: Path) -> None:
    rows_by_split: dict[str, list[dict[str, str]]] = {}
    for split in ("train", "val", "test"):
        with (root / "manifests" / f"skindisnet_{split}_manifest.csv").open(encoding="utf-8-sig", newline="") as handle:
            rows_by_split[split] = list(csv.DictReader(handle))
    families: dict[str, set[str]] = {}
    for split, rows in rows_by_split.items():
        for row in rows:
            if row.get("is_augmented") == "1" and split != "train":
                raise ValueError(f"Augmented sample outside training split: {row['sample_id']}")
            family = row.get("augmentation_parent_id") or row["sample_id"]
            families.setdefault(family, set()).add(split)
    leaked = [family for family, splits in families.items() if len(splits) > 1]
    if leaked:
        raise ValueError(f"Image families cross splits: {leaked[:5]}")


def validate_class_map(class_names: list[str], root: Path) -> None:
    class_map = json.loads((root / "config" / "class_map.json").read_text(encoding="utf-8"))
    if set(class_names) != set(class_map):
        raise ValueError(f"Materialized class folders do not match config/class_map.json: {class_names}")


def expected_calibration_error(labels: list[int], probabilities: list[list[float]], bins: int = 10) -> float:
    if not labels:
        return 0.0
    errors = 0.0
    total = len(labels)
    for lower in [index / bins for index in range(bins)]:
        upper = lower + 1 / bins
        members = [(label, scores) for label, scores in zip(labels, probabilities) if lower <= max(scores) < upper or (upper == 1.0 and max(scores) == upper)]
        if members:
            accuracy = sum(label == max(range(len(scores)), key=scores.__getitem__) for label, scores in members) / len(members)
            confidence = sum(max(scores) for _, scores in members) / len(members)
            errors += len(members) / total * abs(accuracy - confidence)
    return errors


def write_plots(output: Path, history: list[dict[str, float]], matrix: list[list[int]], class_names: list[str]) -> None:
    try:
        import matplotlib.pyplot as plt
    except ImportError:
        return
    figure, axis = plt.subplots(figsize=(7, 6))
    image = axis.imshow(matrix, cmap="Blues")
    figure.colorbar(image, ax=axis)
    axis.set_xticks(range(len(class_names)), class_names, rotation=45, ha="right")
    axis.set_yticks(range(len(class_names)), class_names)
    axis.set_xlabel("Predicted")
    axis.set_ylabel("Actual")
    figure.tight_layout()
    figure.savefig(output / "confusion_matrix.png", dpi=140)
    plt.close(figure)


def write_run_status(output: Path, status: str, **details: object) -> None:
    payload = {"status": status, "updated_at": datetime.now(timezone.utc).isoformat(), **details}
    (output / "run_status.json").write_text(json.dumps(payload, indent=2), encoding="utf-8")


def balanced_subset(dataset, limit_per_class: int | None):
    if not limit_per_class:
        return dataset
    selected: list[int] = []
    counts = {class_index: 0 for class_index in range(len(dataset.classes))}
    for index, target in enumerate(dataset.targets):
        if counts[target] < limit_per_class:
            selected.append(index)
            counts[target] += 1
    from torch.utils.data import Subset
    return Subset(dataset, selected)


def resolve_class_names(dataset) -> list[str]:
    """Return class names from a dataset that may be wrapped in torch Subset."""
    base = dataset
    while hasattr(base, "dataset") and not hasattr(base, "classes"):
        base = base.dataset
    names = getattr(base, "classes", None)
    if not names:
        raise RuntimeError("Unable to resolve class names from the underlying dataset.")
    return list(names)


def write_training_curves(output: Path, history: list[dict[str, float]]) -> None:
    """Save a train-loss / validation-macro-F1 curve.

    This body used to sit after a `return` inside `balanced_subset`, where it was
    unreachable, so no curve was ever written. It is now a real function called
    from `main()`.
    """
    if not history:
        return
    try:
        import matplotlib.pyplot as plt
    except ImportError:
        return
    figure, axis = plt.subplots(figsize=(8, 4))
    epochs = [row["epoch"] for row in history]
    axis.plot(epochs, [row["train_loss"] for row in history], label="train loss")
    axis.plot(epochs, [row["val_macro_f1"] for row in history], label="validation macro F1")
    axis.set_xlabel("Epoch")
    axis.legend()
    figure.tight_layout()
    figure.savefig(output / "training_curves.png", dpi=140)
    plt.close(figure)


def build_model(architecture: str, class_count: int):
    import torch
    from torchvision import models

    constructors = {"efficientnet_b0": models.efficientnet_b0, "resnet50": models.resnet50, "convnext_tiny": models.convnext_tiny}
    if architecture not in constructors:
        raise ValueError(f"Unsupported architecture: {architecture}")
    model = constructors[architecture](weights=None)
    if architecture == "resnet50":
        model.fc = torch.nn.Linear(model.fc.in_features, class_count)
    elif architecture == "efficientnet_b0":
        model.classifier[1] = torch.nn.Linear(model.classifier[1].in_features, class_count)
    else:
        model.classifier[2] = torch.nn.Linear(model.classifier[2].in_features, class_count)
    return model


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--config", type=Path, required=True)
    parser.add_argument("--data", type=Path, help="Materialized directory containing train/val/test class folders")
    parser.add_argument("--root", type=Path, default=Path("."))
    parser.add_argument("--out", type=Path, default=Path("ai/models/experimental"))
    parser.add_argument("--epochs", type=int)
    parser.add_argument("--batch-size", type=int)
    parser.add_argument("--lr", type=float)
    parser.add_argument("--patience", type=int)
    parser.add_argument("--workers", type=int)
    parser.add_argument("--resume", type=Path)
    parser.add_argument("--limit-per-class", type=int)
    parser.add_argument("--experiment-type", default="FULL_EXPERIMENT")
    parser.add_argument("--progress-every", type=int, default=50)
    args = parser.parse_args()
    config = json.loads(args.config.read_text(encoding="utf-8"))
    args.data = args.data or Path(config.get("data_root", "training_data"))
    args.epochs = args.epochs or int(config.get("epochs", 15))
    args.batch_size = args.batch_size or int(config.get("batch_size", 32))
    args.lr = args.lr or float(config.get("learning_rate", 3e-4))
    args.patience = args.patience or int(config.get("patience", 5))
    args.workers = args.workers if args.workers is not None else int(config.get("num_workers", 0))
    args.out.mkdir(parents=True, exist_ok=True)
    set_seed(int(config.get("seed", 42)))
    try:
        validate_manifest_boundaries(args.root)
    except Exception as exc:
        write_run_status(args.out, "FAILED", error=str(exc), experiment_type=args.experiment_type)
        raise

    import torch
    from sklearn.metrics import balanced_accuracy_score, classification_report, confusion_matrix, f1_score, precision_score, recall_score
    from torch import nn
    from torch.utils.data import DataLoader
    from torchvision import datasets, transforms

    requested_device = config.get("device", "auto")
    device = torch.device("cuda" if requested_device in ("auto", "cuda") and torch.cuda.is_available() else "cpu")
    if requested_device == "cuda" and device.type != "cuda":
        raise RuntimeError("CUDA was requested but is not available")
    image_size = tuple(config.get("image_size", [224, 224]))
    # Shared with inference so the two paths cannot drift apart.
    normalize = IMAGENET_NORMALIZE
    train_transform = build_train_transform(image_size)
    eval_transform = build_eval_transform(image_size)
    train_base = datasets.ImageFolder(args.data / "train", transform=train_transform)
    val_base = datasets.ImageFolder(args.data / "val", transform=eval_transform)
    test_base = datasets.ImageFolder(args.data / "test", transform=eval_transform)
    validate_class_map(train_base.classes, args.root)
    train_data = balanced_subset(train_base, args.limit_per_class)
    val_data = balanced_subset(val_base, args.limit_per_class)
    test_data = balanced_subset(test_base, args.limit_per_class)
    # Resolve class names once, before the training loop. `balanced_subset` may
    # return a torch Subset, which has no `.classes`, so unwrap to the base
    # ImageFolder. The checkpoint written inside the loop needs these names.
    class_names = resolve_class_names(train_data)
    train_loader = DataLoader(train_data, batch_size=args.batch_size, shuffle=True, num_workers=args.workers)
    val_loader = DataLoader(val_data, batch_size=args.batch_size, shuffle=False, num_workers=args.workers)
    test_loader = DataLoader(test_data, batch_size=args.batch_size, shuffle=False, num_workers=args.workers)
    write_run_status(args.out, "STARTED", experiment_type=args.experiment_type, device=str(device), architecture=config.get("model", "efficientnet_b0"), train_samples=len(train_data), val_samples=len(val_data), test_samples=len(test_data), classes=train_base.classes)
    model = build_model(config.get("model", "efficientnet_b0"), len(train_base.classes)).to(device)
    counts = torch.bincount(torch.tensor(train_base.targets), minlength=len(train_base.classes)).float()
    criterion = nn.CrossEntropyLoss(weight=(counts.sum() / (len(counts) * counts)).to(device))
    optimizer = torch.optim.AdamW(model.parameters(), lr=args.lr, weight_decay=1e-4)
    scheduler = torch.optim.lr_scheduler.ReduceLROnPlateau(optimizer, mode="max", patience=2, factor=0.3)
    best_f1 = -1.0
    stale = 0
    start_epoch = 1
    history: list[dict[str, float]] = []
    if args.resume:
        resume_checkpoint = torch.load(args.resume, map_location=device)
        model.load_state_dict(resume_checkpoint["model"])
        optimizer.load_state_dict(resume_checkpoint["optimizer"])
        scheduler.load_state_dict(resume_checkpoint["scheduler"])
        start_epoch = int(resume_checkpoint.get("epoch", 0)) + 1
        best_f1 = float(resume_checkpoint.get("best_f1", -1.0))
        history = resume_checkpoint.get("history", [])
    try:
        write_run_status(args.out, "TRAINING", experiment_type=args.experiment_type, device=str(device), architecture=config.get("model", "efficientnet_b0"), train_samples=len(train_data), val_samples=len(val_data), test_samples=len(test_data), classes=train_base.classes)
        for epoch in range(start_epoch, args.epochs + 1):
            epoch_started = time.perf_counter()
            model.train()
            train_loss = 0.0
            total_batches = len(train_loader)
            for batch_index, (images, labels) in enumerate(train_loader, start=1):
                optimizer.zero_grad(set_to_none=True)
                loss = criterion(model(images.to(device)), labels.to(device))
                loss.backward()
                optimizer.step()
                train_loss += loss.item() * labels.size(0)
                if batch_index == 1 or batch_index % args.progress_every == 0 or batch_index == total_batches:
                    elapsed = time.perf_counter() - epoch_started
                    print(f"epoch={epoch} batch={batch_index}/{total_batches} loss={loss.item():.4f} elapsed={elapsed:.1f}s estimated_epoch={elapsed / batch_index * total_batches:.1f}s", flush=True)
            model.eval()
            actual: list[int] = []
            predicted: list[int] = []
            with torch.no_grad():
                for images, labels in val_loader:
                    predicted.extend(model(images.to(device)).argmax(1).cpu().tolist())
                    actual.extend(labels.tolist())
            val_f1 = f1_score(actual, predicted, average="macro", zero_division=0)
            history.append({"epoch": epoch, "train_loss": train_loss / len(train_data), "val_macro_f1": float(val_f1)})
            scheduler.step(val_f1)
            checkpoint = {"model": model.state_dict(), "optimizer": optimizer.state_dict(), "scheduler": scheduler.state_dict(), "epoch": epoch, "best_f1": max(best_f1, val_f1), "history": history, "classes": class_names, "model_name": config.get("model", "efficientnet_b0")}
            torch.save(checkpoint, args.out / "last_checkpoint.pt")
            if val_f1 > best_f1:
                best_f1 = val_f1
                stale = 0
                torch.save(checkpoint, args.out / "model.pt")
            else:
                stale += 1
                if stale >= args.patience:
                    break
    except Exception as exc:
        write_run_status(args.out, "FAILED", error=str(exc), experiment_type=args.experiment_type)
        raise
    write_run_status(args.out, "EVALUATING", experiment_type=args.experiment_type, device=str(device), architecture=config.get("model", "efficientnet_b0"), train_samples=len(train_data), val_samples=len(val_data), test_samples=len(test_data), classes=train_base.classes)
    checkpoint = torch.load(args.out / "model.pt", map_location=device)
    model.load_state_dict(checkpoint["model"])
    model.eval()
    actual, predicted, probabilities = [], [], []
    with torch.no_grad():
        for images, labels in test_loader:
            batch_probabilities = torch.softmax(model(images.to(device)), dim=1)
            predicted.extend(batch_probabilities.argmax(1).cpu().tolist())
            probabilities.extend(batch_probabilities.cpu().tolist())
            actual.extend(labels.tolist())
    matrix = confusion_matrix(actual, predicted).tolist()
    # Class names were already resolved before the training loop; re-resolve from
    # the evaluation dataset so the reported order matches the test split.
    class_names = resolve_class_names(test_data)

    measured = {"accuracy": sum(a == b for a, b in zip(actual, predicted)) / len(actual), "balanced_accuracy": balanced_accuracy_score(actual, predicted), "macro_precision": precision_score(actual, predicted, average="macro", zero_division=0), "macro_recall": recall_score(actual, predicted, average="macro", zero_division=0), "macro_f1": f1_score(actual, predicted, average="macro", zero_division=0), "weighted_f1": f1_score(actual, predicted, average="weighted", zero_division=0), "per_class": classification_report(actual, predicted, target_names=class_names, output_dict=True, zero_division=0), "confusion_matrix": matrix, "expected_calibration_error": expected_calibration_error(actual, probabilities)}
    # Shaped by the shared report builder, so `per_skin_tone` and `per_lighting`
    # are present and empty rather than absent. SkinDisNet carries no skin-tone
    # or lighting labels, so this run cannot fill them: an empty breakdown says
    # "not measured", which is the honest answer and is what stops the gate from
    # reading a missing key as a clean result. `abstention_rate` is unmeasured
    # here for the same reason — this harness evaluates a checkpoint, it does not
    # run the abstaining predictor — so an artifact from this script cannot pass
    # a gate that sets an abstention ceiling. Filling those three fields needs a
    # harness with group labels and an inference pass; see docs/AI_DATA_STRATEGY.md.
    metrics = build_eval_report(measured)
    (args.out / "metrics.json").write_text(json.dumps(metrics, indent=2), encoding="utf-8")
    (args.out / "training_config.json").write_text(json.dumps(config, indent=2), encoding="utf-8")
    (args.out / "class_map.json").write_text(json.dumps(json.loads((args.root / "config/class_map.json").read_text(encoding="utf-8")), indent=2), encoding="utf-8")
    (args.out / "training_history.csv").write_text("epoch,train_loss,val_macro_f1\n" + "\n".join(f"{row['epoch']},{row['train_loss']},{row['val_macro_f1']}" for row in history) + "\n", encoding="utf-8")
    write_plots(args.out, history, matrix, class_names)
    write_training_curves(args.out, history)
    (args.out / "calibration_metadata.json").write_text(json.dumps({"status": "NOT_CALIBRATED", "method": None, "expected_calibration_error": metrics["expected_calibration_error"]}, indent=2), encoding="utf-8")
    metadata = {"model_name": "SkinDisNet classifier", "model_version": args.out.name, "version": args.out.name, "architecture": config.get("model", "efficientnet_b0"), "dataset_name": "SkinDisNet", "dataset_version": "skindisnet_v1", "created_at": __import__("datetime").datetime.now(__import__("datetime").timezone.utc).isoformat(), "classes": class_names, "image_size": list(image_size), "normalization": normalize, "train_sample_count": len(train_data), "val_sample_count": len(val_data), "test_sample_count": len(test_data), "training_samples": len(train_data), "validation_samples": len(val_data), "test_samples": len(test_data), "split_strategy": config.get("split_policy"), "framework_versions": {"torch": torch.__version__}, "framework": "PyTorch", "evaluation_status": "EVALUATED", "metrics": metrics}
    (args.out / "model_metadata.json").write_text(json.dumps(metadata, indent=2), encoding="utf-8")
    write_run_status(args.out, "COMPLETED", experiment_type=args.experiment_type, device=str(device), architecture=config.get("model", "efficientnet_b0"), train_samples=len(train_data), val_samples=len(val_data), test_samples=len(test_data), epochs_completed=len(history), best_validation_macro_f1=best_f1, classes=train_base.classes)
    print(json.dumps({"device": str(device), "output": str(args.out), "metrics": {key: metrics[key] for key in ("balanced_accuracy", "macro_f1", "weighted_f1")}}, indent=2))


if __name__ == "__main__":
    main()



