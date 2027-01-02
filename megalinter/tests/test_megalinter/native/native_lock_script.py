import importlib
import os
import sys

from megalinter import utilstest


# .automation is not a package: its scripts are loaded from their path, once, as they import each other
def load_automation_script(name):
    folder = os.path.join(utilstest.get_root_dir(), ".automation")
    if folder not in sys.path:
        sys.path.append(folder)
    return importlib.import_module(name)


script = load_automation_script("native_lock")
verify_script = load_automation_script("native_lock_verify")
