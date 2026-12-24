"""The official files of a model, as its maker published them on the public model hub.

The hub lists every file of a model at one version. Large files are kept in Git LFS, and for those the hub
gives the sha256 of the bytes. Small files are kept in git itself, and for those it gives only the git blob
id, which is a sha1 over the word blob, the file's length and its bytes. Weight files are nearly always of
the first kind, and most tokenizer files are of the second. Each file says which of the two it has.

No key is ever sent. Everything here is what the hub shows to anyone.
"""
from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass

ADDRESS = "https://huggingface.co/api/models/{repo}/revision/{revision}?blobs=true"
WEIGHTS = (".safetensors", ".gguf", ".bin")
LEFT_BY_TRAINING = {"training_args.bin", "optimizer.bin", "scheduler.bin"}      # these end like weights and hold none
TOKENIZER = {
    "tokenizer.json", "tokenizer_config.json", "tokenizer.model", "vocab.json", "vocab.txt", "merges.txt", "special_tokens_map.json",
    "added_tokens.json", "chat_template.jinja", "chat_template.json", "spiece.model", "sentencepiece.bpe.model", "tekken.json",
}
_NAME = r"(?!\.)[A-Za-z0-9._-]{1,96}(?<!\.)"
_REPO = re.compile(f"{_NAME}/{_NAME}")
_REVISION = re.compile(r"(?!.*\.\.)[A-Za-z0-9._/-]{1,200}")
_SHA256 = re.compile(r"[0-9a-f]{64}")
_COMMIT = re.compile(r"[0-9a-f]{40,64}")


class HubError(ValueError):
    """A model the hub could not give the files of, in one or two sentences for a reader."""


@dataclass(frozen=True)
class Official:
    """The weight files and the tokenizer files of one version of a model.

    Each file is {"path", "size", "sha256", "git_blob"}. A file kept in Git LFS has its `sha256` and no
    `git_blob`. A file kept in git itself has only its `git_blob`, and its `sha256` is None. `revision` is the
    commit the hub served, whatever branch or tag was asked for.
    """
    repo: str
    revision: str
    files: list[dict]


def is_weight(path: str) -> bool:
    name = path.lower().rsplit("/", 1)[-1]
    return name.endswith(WEIGHTS) and name not in LEFT_BY_TRAINING


def _is_tokenizer(path: str) -> bool:
    name = path.lower().rsplit("/", 1)[-1]
    return name in TOKENIZER or name.endswith(".tiktoken")


def _file(entry) -> dict | None:
    """One entry of the hub's list as a file of ours, or None for one that is no weight and no tokenizer file."""
    path = entry.get("rfilename") if isinstance(entry, dict) else None
    if not isinstance(path, str) or not (is_weight(path) or _is_tokenizer(path)):
        return None
    lfs, size, blob = entry.get("lfs"), entry.get("size"), entry.get("blobId")
    sha256 = str(lfs.get("sha256")).lower() if isinstance(lfs, dict) else ""
    kept_in_lfs = isinstance(lfs, dict)
    return {
        "path": path, "size": size if type(size) is int else None, "sha256": sha256 if _SHA256.fullmatch(sha256) else None,
        # The blob id of a file in LFS is the one of a small pointer to it, which says nothing a reader could hold the file to.
        "git_blob": blob if isinstance(blob, str) and not kept_in_lfs else None,
    }


def official(repo: str, revision: str | None = None) -> Official:
    """The official files of a model at one version, which is a branch, a tag or a commit. The main branch is the default."""
    from oiv import wire

    if not isinstance(repo, str) or not _REPO.fullmatch(repo):
        raise HubError("A model on the hub is named by its owner and its own name, as in vendor/model-x. Write it that way.")
    asked = "main" if revision is None else revision
    if not isinstance(asked, str) or not _REVISION.fullmatch(asked):
        raise HubError(f"The version asked for of {repo} is not one the hub could have. Name a branch, a tag or a commit.")
    try:
        document = wire.get_json(ADDRESS.format(repo=repo, revision=asked.replace("/", "%2F")))
    except wire.WireError as error:
        if error.status in (401, 403):      # the hub's answer for a name nobody has, too
            raise HubError(f"The hub shows no model named {repo} to everyone. See that the name is spelled as on the model's page, "
                           "or name a model that is public.") from None
        if error.status == 404:
            raise HubError(f"The hub has no version named {asked} of {repo}. Name a branch, a tag or a commit the model has.") from None
        raise
    commit, entries = (document.get("sha"), document.get("siblings")) if isinstance(document, dict) else (None, None)
    if not isinstance(commit, str) or not _COMMIT.fullmatch(commit) or not isinstance(entries, list):
        raise HubError(f"The hub's answer for {repo} is not the list of files this program knows how to read. Try again later.")
    return Official(repo, commit, sorted((file for file in map(_file, entries) if file), key=lambda file: file["path"]))


def fingerprint(official: Official) -> str:
    """One hash over the weight files of a model, for telling at a glance if two copies are the same weights.

    It is the sha256 over one line per weight file, its sha256, two spaces and its path, with the lines sorted and a
    line end after each. Anyone who has the files gets the same hash from common tools, inside their folder:

        shasum -a 256 *.safetensors | LC_ALL=C sort | shasum -a 256

    The hash covers every weight file the hub lists. For a model published in two formats at once it covers both.
    """
    weights = [file for file in official.files if is_weight(file["path"])]
    if not weights:
        raise HubError(f"The hub lists no weight file for {official.repo}, so it has no fingerprint.")
    for file in weights:
        if not file["sha256"]:
            raise HubError(f"The hub gives no sha256 for {file['path']} of {official.repo}, so the weights have no fingerprint.")
    lines = sorted(f"{file['sha256']}  {file['path']}\n" for file in weights)
    return hashlib.sha256("".join(lines).encode("utf-8")).hexdigest()
