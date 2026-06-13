"""Restricted import support for user-authored drawer code."""

import builtins


class AllowedCodeImports:
    """Allow user code to import only the modules exposed by the drawer API."""

    MODULE_ROOTS = frozenset({"math", "numpy"})

    @classmethod
    def import_module(
        cls,
        name: str,
        globals: dict | None = None,
        locals: dict | None = None,
        fromlist: tuple = (),
        level: int = 0,
    ):
        if level != 0:
            raise ImportError("Relative imports are not available in drawer code")

        root_name = name.split(".", 1)[0]
        if root_name not in cls.MODULE_ROOTS:
            allowed = ", ".join(sorted(cls.MODULE_ROOTS))
            raise ImportError(f"Only these imports are available in drawer code: {allowed}")

        return builtins.__import__(name, globals, locals, fromlist, level)
