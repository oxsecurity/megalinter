import importlib.util
import os

from megalinter import utilstest


# .automation is not a package: the lock generator is loaded from its path
def load_native_lock_script():
    path = os.path.join(utilstest.get_root_dir(), ".automation", "native_lock.py")
    spec = importlib.util.spec_from_file_location("native_lock_script", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


script = load_native_lock_script()
