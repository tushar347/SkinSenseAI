"""Shared preprocessing contract for training and inference.

Training and inference must agree exactly on resize, normalization and class
order, otherwise a checkpoint is silently evaluated on inputs it never saw.
Both paths import their transforms from here so they cannot drift apart.

torch/torchvision are imported lazily inside the builders: the application
image (`requirements-app.txt`) ships without torch, and importing this module
must never fail there.
"""

DEFAULT_IMAGE_SIZE = (224, 224)
IMAGENET_MEAN = (0.485, 0.456, 0.406)
IMAGENET_STD = (0.229, 0.224, 0.225)
IMAGENET_NORMALIZE = (IMAGENET_MEAN, IMAGENET_STD)


def build_eval_transform(image_size=DEFAULT_IMAGE_SIZE):
    """Deterministic transform used for validation, test and inference."""
    from torchvision import transforms

    return transforms.Compose(
        [
            transforms.Resize(tuple(image_size)),
            transforms.ToTensor(),
            transforms.Normalize(IMAGENET_MEAN, IMAGENET_STD),
        ]
    )


def build_train_transform(image_size=DEFAULT_IMAGE_SIZE):
    """Training transform. Colour jitter is deliberately avoided for dermatology."""
    from torchvision import transforms

    return transforms.Compose(
        [
            transforms.Resize(tuple(image_size)),
            transforms.RandomHorizontalFlip(),
            transforms.RandomRotation(8),
            transforms.ToTensor(),
            transforms.Normalize(IMAGENET_MEAN, IMAGENET_STD),
        ]
    )
