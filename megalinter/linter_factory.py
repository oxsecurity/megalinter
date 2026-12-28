import glob
import importlib
import logging
import os
import re

import yaml
from megalinter import Linter, flavor_factory
from megalinter.constants import DESCRIPTOR_YAML_LOADER
from megalinter.native.context import (
    current_platform,
    is_native_mode,
    megalinter_home,
)
from megalinter.native.resolve import apply_native_overrides
from megalinter.utils import DOCKER_DESCRIPTOR_DIR, get_descriptor_dir

# Plugins that the first versions of native mode wrote in the package of MegaLinter
STORED_PLUGIN_REGEX = re.compile(rb"^is_plugin: true\s*$", re.MULTILINE)


# List all defined linters, with the ones of the plugins of the run (descriptors by file name).
# In Docker, a plugin can replace the descriptor having the same file name: native mode refuses it
def list_all_linters(linters_init_params=None, plugin_descriptors=None):
    descriptors = {
        os.path.basename(descriptor_file): load_descriptor(descriptor_file)
        for descriptor_file in list_descriptor_files()
    }
    descriptors.update(plugin_descriptors or {})
    linters = []
    for file_name in sorted(descriptors):
        linters += build_linters(descriptors[file_name], linters_init_params)
    return linters


# List the active linters that can not output SARIF, which is mandatory for them
def list_linters_without_sarif(linters_init_params=None):
    return [
        linter
        for linter in list_all_linters(linters_init_params)
        if linter.disabled is not True
        and linter.is_plugin is not True
        and linter.can_output_sarif is not True
    ]


# Active linters that would report one error whatever the number of their findings:
# errors counting is mandatory too for the linters of MegaLinter, not for plugins
def list_linters_without_errors_count(linters_init_params=None):
    return [
        linter
        for linter in list_all_linters(linters_init_params)
        if linter.disabled is not True
        and linter.is_plugin is not True
        and linter.can_count_errors() is not True
    ]


# List flavor linters
def list_flavor_linters(
    linters_init_params=None, flavor_id="all", plugin_descriptors=None
):
    all_linters = list_all_linters(linters_init_params, plugin_descriptors)
    flavor_linter_ids = flavor_factory.list_flavor_linters(flavor_id)
    linters = []
    for linter in all_linters:
        if linter.name in flavor_linter_ids or linter.is_plugin is True:
            linters += [linter]
        else:
            del linter
    return linters


# List unique linter
def list_linters_by_name(linters_init_params=None, linter_names=None):
    if linter_names is None:
        linter_names = []
    # Only parse descriptors that can contain the requested linters: a linter name
    # always starts with its descriptor id (convention also relied upon by
    # build_linter), so instantiating the 100+ other linters would be wasted time
    descriptor_files = [
        descriptor_file
        for descriptor_file in list_descriptor_files()
        if any(
            linter_name.startswith(
                os.path.basename(descriptor_file)
                .replace(".megalinter-descriptor.yml", "")
                .upper()
                + "_"
            )
            for linter_name in linter_names
        )
    ]
    if len(descriptor_files) == 0:
        descriptor_files = list_descriptor_files()
    linters = []
    for descriptor_file in descriptor_files:
        for linter in build_descriptor_linters(descriptor_file, linters_init_params):
            if linter.name in linter_names:
                linters += [linter]
    return linters


SHARED_LINTER_FILE_SUFFIX = ".megalinter-linter.yml"
shared_linter_definitions_cache: dict[str, dict] = {}


def resolve_linter_extends(linter_descriptor):
    if "extends" not in linter_descriptor:
        return linter_descriptor
    shared_name = linter_descriptor["extends"]
    shared_file = os.path.join(
        get_descriptor_dir(), "shared", shared_name + SHARED_LINTER_FILE_SUFFIX
    )
    if shared_file not in shared_linter_definitions_cache:
        assert os.path.isfile(shared_file), (
            f"Unable to find shared linter definition {shared_file} "
            f"(referenced by extends: {shared_name})"
        )
        with open(shared_file, "r", encoding="utf-8") as f:
            shared_linter_definitions_cache[shared_file] = yaml.load(
                f, Loader=DESCRIPTOR_YAML_LOADER
            )
    shared_definition = shared_linter_definitions_cache[shared_file]
    resolved = {
        **shared_definition,
        **{key: value for key, value in linter_descriptor.items() if key != "extends"},
    }
    for required_key in ["linter_name", "linter_url", "examples"]:
        assert required_key in resolved, (
            f"Missing {required_key} in linter extending {shared_name} "
            f"(not defined in {shared_file} nor in the descriptor entry)"
        )
    return resolved


# List all descriptor files of MegaLinter (one by language), never the ones of the plugins
def list_descriptor_files(descriptors_dir=None):
    descriptors_dir = descriptors_dir or get_descriptor_dir()
    descriptor_files = sorted(
        glob.glob(os.path.join(descriptors_dir, "*.megalinter-descriptor.yml"))
    )
    # The descriptors of a Docker image are the ones its author chose
    if descriptors_dir == DOCKER_DESCRIPTOR_DIR:
        return descriptor_files
    return [file for file in descriptor_files if not is_stored_plugin(file)]


# In native mode, the plugins of the previous runs, of any repository, can still be there
def is_stored_plugin(descriptor_file):
    with open(descriptor_file, "rb") as f:
        return STORED_PLUGIN_REGEX.search(f.read()) is not None


def load_descriptor(file):
    with open(file, "r", encoding="utf-8") as f:
        return yaml.load(f, Loader=DESCRIPTOR_YAML_LOADER)


# Extract descriptor info from descriptor file
def build_descriptor_info(file):
    return resolve_descriptor(load_descriptor(file))


def resolve_descriptor(descriptor):
    return {
        **descriptor,
        "linters": [
            resolve_linter_extends(linter_descriptor)
            for linter_descriptor in descriptor.get("linters", [])
        ],
    }


# Build linter instances from a descriptor file name, and initialize them
def build_descriptor_linters(file, linter_init_params=None, linter_names=None):
    return build_linters(load_descriptor(file), linter_init_params, linter_names)


# Build linter instances from the content of a descriptor, and initialize them
def build_linters(language_descriptor, linter_init_params=None, linter_names=None):
    if linter_names is None:
        linter_names = []
    linters = []

    # Build common attributes
    common_attributes = {}
    for attr_key, attr_value in language_descriptor.items():
        if attr_key not in ["linters", "install"]:
            common_attributes[attr_key] = attr_value
        elif attr_key == "install":
            common_attributes["descriptor_install"] = attr_value

    # Browse linters defined for language
    for linter_descriptor in language_descriptor.get("linters", []):
        if (
            len(linter_names) > 0
            and linter_descriptor["linter_name"] not in linter_names
        ):
            continue
        linter_descriptor = resolve_linter_extends(linter_descriptor)
        if is_native_mode():
            linter_descriptor = apply_native_overrides(
                linter_descriptor,
                current_platform(),
                language_descriptor["descriptor_id"],
                language_descriptor.get("install"),
                megalinter_home(),
            )

        # Use custom class if defined in file
        linter_class = Linter
        if linter_descriptor.get("class"):
            linter_class_file_name = os.path.splitext(
                os.path.basename(linter_descriptor.get("class"))
            )[0]
            try:
                linter_module = importlib.import_module(
                    ".linters." + linter_class_file_name, package=__package__
                )
            except ModuleNotFoundError as e:
                # Descriptors baked in a docker image can reference a linter
                # class that no longer exists in the code, for example when a
                # linter has been removed in a major version. Skip the linter
                # instead of crashing, but let unrelated import errors raised
                # from within the class module propagate.
                if e.name != f"{__package__}.linters.{linter_class_file_name}":
                    raise
                logging.warning(
                    f"Linter class {linter_class_file_name} not found: skipping "
                    f"{linter_descriptor.get('linter_name')}, as it has been "
                    "removed from this version of MegaLinter"
                )
                continue
            linter_class = getattr(linter_module, linter_class_file_name)

        # Create a Linter class instance by linter
        instance_attributes = {**common_attributes, **linter_descriptor}
        linter_instance = linter_class(linter_init_params, instance_attributes)
        linters += [linter_instance]

    return linters


# Build a single linter instance from language and linter name
def build_linter(language, linter_name, linter_init_params=None):
    language_descriptor_file = (
        get_descriptor_dir()
        + os.path.sep
        + language.lower()
        + ".megalinter-descriptor.yml"
    )
    assert os.path.isfile(
        language_descriptor_file
    ), f"Unable to find {language_descriptor_file}"
    linters = build_descriptor_linters(
        language_descriptor_file, linter_init_params, [linter_name]
    )
    assert (
        len(linters) == 1
    ), f"Unable to find linter {linter_name} in {language_descriptor_file}"
    return linters[0]


# Sort groups of linters by speed
def sort_linters_groups_by_speed(linters_groups):
    # Calculate sum of linter speeds in the group
    linter_groups_speed_points = list(
        map(lambda x: [sum(i.linter_speed for i in x), x], linters_groups)
    )
    # Sort by slower to faster
    linter_groups_speed_points.sort(key=lambda x: x[0])
    linters_groups = list(map(lambda x: x[1], linter_groups_speed_points))
    return linters_groups
