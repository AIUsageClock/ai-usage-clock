import shutil
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

from aiusageclock.config import BrowserAccount, Config
from aiusageclock.local_usage import service as service_module
from aiusageclock.local_usage.service import (
    LocalUsageService,
    assigned_account,
    comparison_period_id,
    provider_for_account,
)
from aiusageclock.local_usage.store import RETENTION_DAYS

FIXTURES = Path(__file__).parent / "fixtures" / "local_usage"
# The fixture logs are dated 2026-09-10; a fixed clock keeps retention stable.
NOW = datetime(2026, 9, 10, 18, 0, tzinfo=timezone.utc)


@pytest.fixture
def tracked_config(tmp_path):
    claude = tmp_path / "logs" / "claude" / "projects"
    codex = tmp_path / "logs" / "codex"
    shutil.copytree(FIXTURES / "claude" / "projects", claude)
    shutil.copytree(FIXTURES / "codex" / "sessions", codex / "sessions")
    config = Config()
    config.local_usage.enabled = True
    config.local_usage.claude.account_id = "claude"
    config.local_usage.claude.log_root = str(claude)
    config.local_usage.codex.account_id = "codex"
    config.local_usage.codex.log_root = str(codex)
    return config


def test_assignment_requires_tracking_on_and_a_matching_account(tracked_config):
    assert assigned_account(tracked_config, "claude") == "claude"
    assert provider_for_account(tracked_config, "codex") == "codex"

    tracked_config.local_usage.enabled = False
    assert assigned_account(tracked_config, "claude") is None

    tracked_config.local_usage.enabled = True
    tracked_config.local_usage.claude.account_id = "codex"  # wrong kind
    assert assigned_account(tracked_config, "claude") is None


def test_removing_the_assigned_account_pauses_instead_of_reassigning(tracked_config):
    tracked_config.browser_accounts.append(BrowserAccount(id="claude-2", kind="claude"))
    tracked_config.browser_accounts = [
        a for a in tracked_config.browser_accounts if a.id != "claude"
    ]

    assert assigned_account(tracked_config, "claude") is None
    service = LocalUsageService(tracked_config)
    try:
        assert [s.provider for s in service.sources()] == ["codex"]
    finally:
        service.shutdown()


def test_renaming_or_reordering_accounts_keeps_the_assignment(tracked_config):
    tracked_config.browser_accounts.reverse()
    for account in tracked_config.browser_accounts:
        account.name = "Renamed"

    assert assigned_account(tracked_config, "claude") == "claude"


def test_reassigning_or_moving_folder_starts_new_comparison_period(tracked_config):
    before = comparison_period_id(tracked_config, "claude")
    tracked_config.local_usage.claude.log_root = "elsewhere"
    moved = comparison_period_id(tracked_config, "claude")
    tracked_config.local_usage.claude.account_id = "claude-2"

    assert len({before, moved, comparison_period_id(tracked_config, "claude")}) == 3


def test_run_sync_imports_assigned_providers(tracked_config, tmp_path):
    service = LocalUsageService(tracked_config, base_dir=tmp_path / "data", now=lambda: NOW)
    try:
        results = service.run_sync()
        assert {r.provider for r in results} == {"claude", "codex"}
        assert service.store.row_count("claude") == 4
        assert service.store.row_count("codex") > 0
    finally:
        service.shutdown()


def test_retention_pruning_uses_the_injected_clock(tracked_config, tmp_path):
    kept = LocalUsageService(tracked_config, base_dir=tmp_path / "kept", now=lambda: NOW)
    try:
        kept.run_sync()
        assert kept.store.row_count("claude") == 4
        assert kept.store.row_count("codex") > 0
    finally:
        kept.shutdown()

    later = NOW + timedelta(days=RETENTION_DAYS + 5)
    pruned = LocalUsageService(tracked_config, base_dir=tmp_path / "pruned", now=lambda: later)
    try:
        results = pruned.run_sync()
        # Rows were imported (not skipped by an error), then pruned away.
        assert {r.provider for r in results} == {"claude", "codex"}
        assert all(r.parsed > 0 for r in results)
        assert pruned.store.row_count("claude") == 0
        assert pruned.store.row_count("codex") == 0
    finally:
        pruned.shutdown()


def test_clear_data_deletes_only_the_database(tracked_config, tmp_path):
    data = tmp_path / "data"
    data.mkdir()
    (data / "history.jsonl").write_text("{}\n", encoding="utf-8")
    service = LocalUsageService(tracked_config, base_dir=data, now=lambda: NOW)
    service.run_sync()
    log_file = Path(tracked_config.local_usage.claude.log_root) / "c--proj" / "sess-a.jsonl"

    service.clear_data()

    assert not (data / "local_usage.sqlite").exists()
    assert (data / "history.jsonl").exists()
    assert log_file.exists()
    assert service.store.row_count("claude") == 0  # store reopens empty
    service.shutdown()


def test_start_from_now_then_import_history_clears_it(tracked_config, tmp_path, monkeypatch):
    service = LocalUsageService(tracked_config, base_dir=tmp_path / "data", now=lambda: NOW)
    requested = []
    monkeypatch.setattr(service, "request_import", lambda kind="incremental": requested.append(kind))
    try:
        service.start_from_now()
        assert tracked_config.local_usage.claude.start_from == NOW.isoformat(timespec="seconds")

        service.import_history()

        assert tracked_config.local_usage.claude.start_from is None
        assert requested == [service_module.BACKFILL]
    finally:
        service.shutdown()


def test_importer_receives_the_injected_clock(tracked_config, tmp_path):
    service = LocalUsageService(tracked_config, base_dir=tmp_path / "data", now=lambda: NOW)
    try:
        service.run_sync()
        assert service.store.last_import("claude") == NOW
        assert service.store.last_import("codex") == NOW
    finally:
        service.shutdown()


def test_background_import_emits_finished(tracked_config, tmp_path, qtbot):
    service = LocalUsageService(tracked_config, base_dir=tmp_path / "data", now=lambda: NOW)
    try:
        with qtbot.waitSignal(service.import_finished, timeout=10000) as signal:
            assert service.request_import()
        assert {r.provider for r in signal.args[0]} == {"claude", "codex"}
    finally:
        service.shutdown()


def test_request_import_does_nothing_without_tracked_providers(tmp_path):
    service = LocalUsageService(Config(), base_dir=tmp_path / "data")
    try:
        assert service.request_import() is False
        assert not service.is_running()
    finally:
        service.shutdown()
