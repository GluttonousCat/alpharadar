import hashlib
import json

import pytest

from workflows.quant.studies import provenance


NAME = "workflows/quant/studies/example.py"
SOURCE = b"# research source\n"
SOURCE_SHA = hashlib.sha256(SOURCE).hexdigest()


@pytest.fixture
def study(tmp_path):
    live = tmp_path / NAME
    live.parent.mkdir(parents=True)
    live.write_bytes(SOURCE)
    folder = tmp_path / "output" / "experiment"
    folder.mkdir(parents=True)
    return tmp_path, folder / "declaration.json"


def declared(hashes):
    return {"code_sha256": hashes, "parameters": {"version": 4}, "inputs": {"prices.csv": "frozen"}}


def test_new_manifest_and_archive_use_actual_canonical_bytes(study):
    root, manifest = study
    value = declared(provenance.source_hashes(root, [NAME]))
    provenance.freeze(manifest, value, source_root=root)
    assert json.loads(manifest.read_text(encoding="utf-8")) == declared({NAME: SOURCE_SHA})
    assert (manifest.parent / "source" / NAME).read_bytes() == SOURCE
    (root / NAME).write_bytes(b"changed research")
    with pytest.raises(ValueError, match="Frozen experiment changed"):
        provenance.freeze(manifest, declared(provenance.source_hashes(root, [NAME])), source_root=root)
    (root / NAME).unlink()
    with pytest.raises(FileNotFoundError):
        provenance.source_hashes(root, [NAME])


def test_resume_keeps_the_original_manifest_and_checks_the_archive(study):
    root, manifest = study
    frozen = json.dumps(declared({NAME: SOURCE_SHA}), sort_keys=True).encode()
    manifest.write_bytes(frozen)
    provenance.freeze(manifest, declared({NAME: SOURCE_SHA}), source_root=root)
    assert manifest.read_bytes() == frozen
    archived = manifest.parent / "source" / NAME
    assert archived.read_bytes() == SOURCE
    archived.write_bytes(b"damaged archive")
    with pytest.raises(ValueError, match="archive changed"):
        provenance.freeze(manifest, declared({NAME: SOURCE_SHA}), source_root=root)


def test_only_the_whole_declaration_may_match(study):
    root, manifest = study
    provenance.freeze(manifest, declared({NAME: SOURCE_SHA}))
    for changed in (
        declared({NAME: "later changes"}),
        declared({NAME: SOURCE_SHA, "extra.py": SOURCE_SHA}),
        {**declared({NAME: SOURCE_SHA}), "parameters": {"version": 5}},
        {**declared({NAME: SOURCE_SHA}), "inputs": {"prices.csv": "changed"}},
    ):
        with pytest.raises(ValueError, match="Frozen experiment changed"):
            provenance.freeze(manifest, changed)


def test_declared_source_changed_before_archive(study):
    root, manifest = study
    (root / NAME).write_bytes(b"changed after hashing")
    with pytest.raises(ValueError, match="changed while archiving"):
        provenance.freeze(manifest, declared({NAME: SOURCE_SHA}), source_root=root)
    assert not (manifest.parent / "source" / NAME).exists()
    (root / NAME).write_bytes(SOURCE)
    provenance.freeze(manifest, declared({NAME: SOURCE_SHA}), source_root=root)
    assert (manifest.parent / "source" / NAME).read_bytes() == SOURCE
