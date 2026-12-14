from concurrent.futures import ThreadPoolExecutor
from threading import Event

import pytest

from protocol.v1.runtime.journal_lock import journal_lock, replace_with_appended_row
from protocol.v1.runtime.knowledge_source_intake import prepare_pasted_knowledge_preview
from protocol.v1.runtime.native_knowledge_store import NativeKnowledgeStore
from protocol.v1.runtime.native_write_store import ApplyValidation
from datetime import datetime, timezone


def test_shared_lock_serializes_writer_and_does_not_initialize_read_only_store(tmp_path):
    lock = tmp_path / "journal.lock"
    with pytest.raises(FileNotFoundError):
        with journal_lock(tmp_path, lock, exclusive=False, read_only=True):
            pass
    assert not lock.exists()
    lock.touch()
    attempting, acquired = Event(), Event()

    def write():
        attempting.set()
        with journal_lock(tmp_path, lock, exclusive=True):
            acquired.set()

    with ThreadPoolExecutor(max_workers=1) as workers:
        with journal_lock(tmp_path, lock, exclusive=False, read_only=True):
            writer = workers.submit(write)
            assert attempting.wait(5)
            assert not acquired.wait(0.1)
        writer.result(timeout=5)
    assert acquired.is_set()


def test_complete_journal_replacement_and_native_knowledge_readback(tmp_path):
    journal = tmp_path / "synthetic.jsonl"
    replace_with_appended_row(journal, b'{"one":1}\n')
    replace_with_appended_row(journal, b'{"two":2}\n')
    assert journal.read_bytes() == b'{"one":1}\n{"two":2}\n'

    store = NativeKnowledgeStore(tmp_path / "knowledge")
    now = datetime(2026, 1, 1, tzinfo=timezone.utc)
    preview, review = prepare_pasted_knowledge_preview({"source_material": {
        "text": "A synthetic order backlog increased.", "source_kind": "mentor_note",
        "candidates": [{"quote": "A synthetic order backlog increased.",
                        "subject_refs": ["synthetic:issuer"]}],
    }}, store, now=now)
    assert preview, review
    store.commit(preview=preview, validation=ApplyValidation(True, "approved", "knowledge.write", None, "synthetic"),
                 committed_at=now)
    assert len(NativeKnowledgeStore(store.root, read_only=True).read_journal()) == 1
