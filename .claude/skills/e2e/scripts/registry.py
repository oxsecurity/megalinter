# Sizes of the published images, read from the manifests of ghcr.io: nothing is pulled
import json
import time
import urllib.error
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone

REGISTRY = "https://ghcr.io"
OWNER = "oxsecurity"
PLATFORM = ("linux", "amd64")
ACCEPT = ", ".join(
    [
        "application/vnd.oci.image.index.v1+json",
        "application/vnd.docker.distribution.manifest.list.v2+json",
        "application/vnd.oci.image.manifest.v1+json",
        "application/vnd.docker.distribution.manifest.v2+json",
    ]
)
RETRIES = 4


def get_json(url, headers=None):
    for attempt in range(RETRIES):
        try:
            request = urllib.request.Request(url, headers=headers or {})
            with urllib.request.urlopen(request, timeout=60) as response:
                return json.load(response)
        except urllib.error.HTTPError as error:
            if error.code in (401, 403, 404):
                return None
            if attempt == RETRIES - 1:
                raise
        except (OSError, ValueError):
            if attempt == RETRIES - 1:
                raise
        time.sleep(3 * (attempt + 1))
    return None


# {"mb": compressed size, "age_days": age of the image}, or None when it is not published
def image_info(name, tag):
    repository = f"{OWNER}/{name}"
    token = get_json(f"{REGISTRY}/token?scope=repository:{repository}:pull")
    if token is None:
        return None
    headers = {"Authorization": f"Bearer {token['token']}", "Accept": ACCEPT}
    base = f"{REGISTRY}/v2/{repository}"
    manifest = get_json(f"{base}/manifests/{tag}", headers)
    if manifest is None:
        return None
    if "manifests" in manifest:
        digests = [
            item["digest"]
            for item in manifest["manifests"]
            if (
                item.get("platform", {}).get("os"),
                item.get("platform", {}).get("architecture"),
            )
            == PLATFORM
        ]
        if not digests:
            return None
        manifest = get_json(f"{base}/manifests/{digests[0]}", headers)
    config = get_json(f"{base}/blobs/{manifest['config']['digest']}", headers) or {}
    return {
        "mb": sum(layer["size"] for layer in manifest["layers"]) / 1024 / 1024,
        "age_days": age_days(config.get("created")),
    }


def age_days(created):
    if not created:
        return None
    # Python reads at most 6 digits of fraction, Docker writes 9
    created = created.split(".")[0].rstrip("Z")
    date = datetime.fromisoformat(created).replace(tzinfo=timezone.utc)
    return (datetime.now(timezone.utc) - date).days


def images_info(names, tags):
    keys = [(name, tag) for name in names for tag in tags]
    with ThreadPoolExecutor(max_workers=12) as pool:
        return dict(zip(keys, pool.map(lambda key: image_info(*key), keys)))
