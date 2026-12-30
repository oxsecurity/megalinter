import yaml
from megalinter.constants import DESCRIPTOR_YAML_LOADER
from megalinter.linter_factory import list_descriptor_files, resolve_linter_extends
from megalinter.native.resolve import NativeLinterSpec


def load_native_specs(descriptor_dir=None, only=None):
    specs = []
    for descriptor_file in list_descriptor_files(descriptor_dir):
        with open(descriptor_file, "r", encoding="utf-8") as f:
            descriptor = yaml.load(f, Loader=DESCRIPTOR_YAML_LOADER)
        descriptor_id = descriptor["descriptor_id"]
        for linter in descriptor.get("linters", []):
            spec = NativeLinterSpec(
                descriptor_id,
                descriptor.get("install"),
                resolve_linter_extends(linter),
                descriptor_file,
            )
            if only and descriptor_id not in only and spec.key not in only:
                continue
            specs.append(spec)
    return specs
