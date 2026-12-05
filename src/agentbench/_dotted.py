"""Import classes from dotted ``module.Class`` paths with readable errors."""

import importlib
from typing import Any


def import_subclass(path: str, base: type[Any], base_name: str) -> type[Any]:
    """Import ``path`` (``package.module.ClassName``) and check it extends ``base``.

    Raises ``ValueError`` when the module or attribute cannot be resolved and
    ``TypeError`` when the target is not a subclass of ``base``. Every message
    names the full dotted path.
    """
    module_path, _, class_name = path.rpartition(".")
    try:
        module = importlib.import_module(module_path)
    except ImportError as exc:
        raise ValueError(f"Cannot import '{path}': {exc}") from exc
    try:
        cls: Any = getattr(module, class_name)
    except AttributeError as exc:
        raise ValueError(
            f"Cannot import '{path}': module '{module_path}' has no attribute '{class_name}'"
        ) from exc
    if not (isinstance(cls, type) and issubclass(cls, base)):
        raise TypeError(f"'{path}' must be a class inheriting from {base_name}")
    return cls
