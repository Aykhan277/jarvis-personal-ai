"""Tests for structured user profile generation."""

from __future__ import annotations

import json

from openjarvis.memory.profile import (
    PROFILE_SCHEMA_VERSION,
    ProfileManager,
    build_user_profile,
    load_user_profile,
)
from openjarvis.memory.store import (
    TRUST_AUTO,
    TRUST_TRUSTED,
    TRUST_UNTRUSTED,
    Fact,
    LocalFactStore,
)


class FakeFactStore:
    def __init__(self, facts):
        self.facts = list(facts)

    def list(self):
        return list(self.facts)


def test_profile_classifies_facts_and_preserves_provenance(tmp_path):
    facts = [
        Fact(
            text="User prefers concise answers",
            source="auto",
            created_at=100.0,
            trust=TRUST_AUTO,
        ),
        Fact(
            text="User is a student",
            source="manual",
            created_at=200.0,
            trust=TRUST_TRUSTED,
        ),
    ]
    store = FakeFactStore(facts)
    destination = tmp_path / "profile.json"

    profile = build_user_profile(store, destination)

    assert profile.schema_version == PROFILE_SCHEMA_VERSION
    assert profile.source_fact_count == 2
    assert [entry.category for entry in profile.entries] == [
        "preference",
        "profile",
    ]
    assert profile.entries[0].source == "auto"
    assert profile.entries[0].trust == TRUST_AUTO
    assert profile.entries[1].source == "manual"
    assert profile.entries[1].trust == TRUST_TRUSTED
    assert all(entry.recallable for entry in profile.entries)
    assert destination.exists()


def test_untrusted_fact_is_preserved_but_not_recallable(tmp_path):
    store = FakeFactStore(
        [
            Fact(
                text="Untrusted content for review",
                source="auto",
                created_at=300.0,
                trust=TRUST_UNTRUSTED,
            )
        ]
    )

    profile = build_user_profile(store, tmp_path / "profile.json")

    assert len(profile.entries) == 1
    assert profile.entries[0].trust == TRUST_UNTRUSTED
    assert profile.entries[0].recallable is False
    assert profile.recallable_entries() == []


def test_unknown_fact_is_marked_for_review(tmp_path):
    store = FakeFactStore(
        [Fact(text="A statement with no known category", created_at=1.0)]
    )

    profile = build_user_profile(store, tmp_path / "profile.json")

    entry = profile.entries[0]
    assert entry.category == "uncategorized"
    assert entry.confidence == 0.0
    assert entry.needs_review is True


def test_profile_round_trip(tmp_path):
    destination = tmp_path / "profile.json"
    store = FakeFactStore(
        [
            Fact(
                text="User wants to learn Python",
                source="auto",
                created_at=123.0,
                trust=TRUST_AUTO,
            )
        ]
    )

    original = build_user_profile(store, destination)
    loaded = load_user_profile(destination)

    assert loaded.to_dict() == original.to_dict()


def test_source_fact_file_is_not_modified(tmp_path):
    facts_path = tmp_path / "memory_facts.jsonl"
    profile_path = tmp_path / "user_profile.json"

    source_store = LocalFactStore(facts_path)
    source_store.add("User prefers concise answers", source="auto")
    source_store.add(
        "User is a student",
        source="manual",
        trust=TRUST_TRUSTED,
    )

    before = facts_path.read_bytes()
    before_count = source_store.count()

    build_user_profile(source_store, profile_path)

    after = facts_path.read_bytes()

    assert after == before
    assert source_store.count() == before_count
    assert profile_path.exists()


def test_profile_json_contains_metadata(tmp_path):
    destination = tmp_path / "profile.json"
    store = FakeFactStore(
        [
            Fact(
                text="User has a project",
                source="test",
                created_at=42.0,
                trust=TRUST_AUTO,
            )
        ]
    )

    build_user_profile(store, destination)
    data = json.loads(destination.read_text(encoding="utf-8"))

    assert data["schema_version"] == PROFILE_SCHEMA_VERSION
    assert data["source_fact_count"] == 1
    assert data["entries"][0]["source"] == "test"
    assert data["entries"][0]["trust"] == TRUST_AUTO
    assert data["entries"][0]["category"] == "project"


def test_azerbaijani_categories_are_classified_conservatively(tmp_path):
    facts = [
        Fact(text="Mən qısa cavablara üstünlük verirəm", created_at=1),
        Fact(text="Məqsədim Python öyrənməkdir", created_at=2),
        Fact(text="Yeni layihə qururam", created_at=3),
        Fact(text="Büdcə məhdudiyyətim var", created_at=4),
        Fact(text="Bu mənim tapşırığımdır", created_at=5),
        Fact(text="Mən tələbəyəm", created_at=6),
        Fact(text="Qeyri-müəyyən məlumat", created_at=7),
    ]
    profile = build_user_profile(FakeFactStore(facts), tmp_path / "profile.json")
    assert [entry.category for entry in profile.entries] == [
        "preference", "goal", "project", "constraint", "task", "profile",
        "uncategorized",
    ]
    assert profile.entries[-1].needs_review is True


def test_identifiers_are_stable_and_content_is_preserved(tmp_path):
    fact = Fact(
        text="User prefers tea exactly as stated", source="synthetic", created_at=12.5,
        trust=TRUST_AUTO,
    )
    first = build_user_profile(FakeFactStore([fact]), tmp_path / "one.json")
    second = build_user_profile(FakeFactStore([fact]), tmp_path / "two.json")
    assert first.entries[0].id == second.entries[0].id
    assert first.entries[0].content == fact.text
    assert first.entries[0].created_at == fact.created_at


def test_profile_manager_exposes_filtered_read_only_views(tmp_path):
    destination = tmp_path / "profile.json"
    build_user_profile(FakeFactStore([
        Fact(text="User prefers tea", created_at=1, trust=TRUST_AUTO),
        Fact(text="Unclear synthetic statement", created_at=2, trust=TRUST_UNTRUSTED),
    ]), destination)
    manager = ProfileManager(destination)
    assert [entry.category for entry in manager.entries("preference")] == ["preference"]
    assert len(manager.recallable_entries()) == 1
    assert len(manager.entries_for_review()) == 1
    assert manager.entries_for_review()[0].trust == TRUST_UNTRUSTED


def test_empty_store_and_malformed_profile_input(tmp_path):
    destination = tmp_path / "empty.json"
    profile = build_user_profile(FakeFactStore([]), destination)
    assert profile.entries == []
    assert profile.source_fact_count == 0
    assert load_user_profile(destination).entries == []

    malformed = tmp_path / "malformed.json"
    malformed.write_text('{"schema_version": 1, "entries": "bad"}', encoding="utf-8")
    import pytest
    with pytest.raises(ValueError, match="entries must be a list"):
        load_user_profile(malformed)

    malformed.write_text('{"schema_version": 1, "entries": [{}]}', encoding="utf-8")
    with pytest.raises(ValueError, match="Malformed user profile"):
        load_user_profile(malformed)



def _manager_with_profile_recall_flag(tmp_path, *, trust, recallable):
    destination = tmp_path / f"profile-{trust or 'legacy'}-{recallable}.json"
    profile = build_user_profile(
        FakeFactStore([Fact(text="Synthetic profile fact", trust=trust)]),
        destination,
    )
    data = profile.to_dict()
    data["entries"][0]["recallable"] = recallable
    destination.write_text(json.dumps(data), encoding="utf-8")
    return ProfileManager(destination)


def test_manager_rejects_untrusted_entry_with_recallable_flag(tmp_path):
    manager = _manager_with_profile_recall_flag(
        tmp_path, trust=TRUST_UNTRUSTED, recallable=True
    )
    assert manager.recallable_entries() == []


def test_manager_rejects_unknown_trust_with_recallable_flag(tmp_path):
    manager = _manager_with_profile_recall_flag(
        tmp_path, trust="future-tier", recallable=True
    )
    assert manager.recallable_entries() == []


def test_manager_rejects_trusted_entry_without_recallable_flag(tmp_path):
    manager = _manager_with_profile_recall_flag(
        tmp_path, trust=TRUST_TRUSTED, recallable=False
    )
    assert manager.recallable_entries() == []


def test_manager_allows_trusted_entry_with_recallable_flag(tmp_path):
    manager = _manager_with_profile_recall_flag(
        tmp_path, trust=TRUST_TRUSTED, recallable=True
    )
    entries = manager.recallable_entries()
    assert len(entries) == 1
    assert entries[0].trust == TRUST_TRUSTED


def test_manager_fails_closed_for_malformed_profile_recall_fields(tmp_path):
    manager = _manager_with_profile_recall_flag(
        tmp_path, trust=TRUST_TRUSTED, recallable=True
    )
    data = manager.load().to_dict()
    data["entries"][0]["trust"] = ["trusted"]
    manager.path.write_text(json.dumps(data), encoding="utf-8")
    assert manager.recallable_entries() == []

    data["entries"][0]["trust"] = TRUST_TRUSTED
    data["entries"][0]["recallable"] = "true"
    manager.path.write_text(json.dumps(data), encoding="utf-8")
    assert manager.recallable_entries() == []
