"""Stage 36 Task 11: `atlas research TICKER --date DAY` (plan D11): routing next to `signal` and
`pairs`, the recorded replay offline, the outputs, the exit codes and `--evaluate`."""

import json
import re
import shutil
import sys
from datetime import date
from pathlib import Path

import pytest
from typer.testing import CliRunner

_UNIT = Path(__file__).resolve().parents[1]
for _path in (_UNIT / "orchestration", _UNIT / "agents" / "thesis", _UNIT / "agents"):
    if str(_path) not in sys.path:
        sys.path.append(str(_path))

from replay_world import AS_OF, NAME, SYMBOL, make_fixtures  # noqa: E402
from thesis_helpers import T0, make_thesis, thesis_id  # noqa: E402

from atlas.agents.thesis.registry import ThesisRegistry  # noqa: E402
from atlas.cli.app import app  # noqa: E402
from atlas.core.storage import Lake, get_database  # noqa: E402
from atlas.core.types import ThesisStatus  # noqa: E402

DAY = AS_OF.isoformat()
BASE_ENV = {"COLUMNS": "200", "NO_COLOR": "1"}


def _plain(text: str) -> str:
    return re.sub(r"\x1b\[[0-9;]*m", "", text)


@pytest.fixture(scope="module")
def fixtures(tmp_path_factory: pytest.TempPathFactory) -> Path:
    return make_fixtures(tmp_path_factory.mktemp("cli-bundle"))


def invoke(env: dict[str, str] | None, *args: str) -> object:
    return CliRunner().invoke(app, ["research", *args], env={**BASE_ENV, **(env or {})})


def replay_args(fixtures: Path, out: Path, *more: str) -> list[str]:
    return ["--date", DAY, "--replay", "--fixtures", str(fixtures), "--out", str(out), *more]


def offline_env(tmp_path: Path) -> dict[str, str]:
    """No keys and a lake path that does not exist."""
    return {
        "ATLAS__DATA__LAKE_PATH": str(tmp_path / "no-lake"),
        "DEEPSEEK_API_KEY": "",
        "ANTHROPIC_API_KEY": "",
    }


def test_the_replay_prints_and_writes_the_thesis_offline(fixtures: Path, tmp_path: Path) -> None:
    out = tmp_path / "out"
    result = invoke(offline_env(tmp_path), SYMBOL, *replay_args(fixtures, out))
    text = _plain(result.output)  # type: ignore[attr-defined]
    assert result.exit_code == 0, text  # type: ignore[attr-defined]
    assert "AAPL LONG thesis, 2024-05-01" in text
    assert "Kill criteria" in text and "drawdown_from_entry(0.12)" in text
    body = json.loads((out / "thesis.json").read_text("utf-8"))
    assert body["mode"] == "replay"
    assert body["thesis"]["ticker"] == SYMBOL and body["thesis"]["as_of"] == DAY
    assert body["rationale"] and body["review"]["action"] == "none"
    assert body["review"]["criteria"][0]["status"] == "clear"
    html = (out / "thesis.html").read_text("utf-8")
    assert html.startswith("<!DOCTYPE html>") and "AAPL" in html
    assert (out / "research.log").is_file()
    assert not (tmp_path / "no-lake").exists()  # a replay needs no lake


def test_the_two_spellings_route_alike(fixtures: Path, tmp_path: Path) -> None:
    short = invoke(offline_env(tmp_path), SYMBOL, *replay_args(fixtures, tmp_path / "a"))
    long = invoke(offline_env(tmp_path), "thesis", SYMBOL, *replay_args(fixtures, tmp_path / "b"))
    assert short.exit_code == long.exit_code == 0  # type: ignore[attr-defined]
    a = json.loads((tmp_path / "a" / "thesis.json").read_text("utf-8"))
    b = json.loads((tmp_path / "b" / "thesis.json").read_text("utf-8"))
    a.pop("run_id"), b.pop("run_id")
    assert a == b


def test_a_lowercase_ticker_is_accepted(fixtures: Path, tmp_path: Path) -> None:
    result = invoke(offline_env(tmp_path), "aapl", *replay_args(fixtures, tmp_path / "o"))
    assert result.exit_code == 0  # type: ignore[attr-defined]


def test_without_out_the_files_go_under_the_runs_folder(fixtures: Path, tmp_path: Path) -> None:
    env = {**offline_env(tmp_path), "ATLAS__DATA__LAKE_PATH": str(tmp_path / "lake")}
    result = invoke(
        env, SYMBOL, "--date", DAY, "--replay", "--fixtures", str(fixtures), "--no-html"
    )
    assert result.exit_code == 0, result.output  # type: ignore[attr-defined]
    found = list((tmp_path / "lake" / "runs").glob(f"*/research/{SYMBOL}-{DAY}/thesis.json"))
    assert len(found) == 1
    assert not (found[0].parent / "thesis.html").exists()  # --no-html


def test_help_lists_the_commands_and_the_thesis_usage(fixtures: Path) -> None:
    result = invoke(None, "--help")
    text = _plain(result.output)  # type: ignore[attr-defined]
    assert result.exit_code == 0  # type: ignore[attr-defined]
    assert "signal" in text and "pairs" in text and "atlas research TICKER" in text
    for command in ("signal", "pairs", "thesis"):
        helped = invoke(None, command, "--help")
        assert helped.exit_code == 0, command  # type: ignore[attr-defined]
    thesis_help = _plain(invoke(None, "thesis", "--help").output)  # type: ignore[attr-defined]
    for option in ("--date", "--replay", "--fixtures", "--out", "--no-html", "--evaluate"):
        assert option in thesis_help


@pytest.mark.parametrize(
    "args",
    [
        ["TOOLONGTICKER1", "--date", DAY],
        ["A A", "--date", DAY],
        ["1AAPL", "--date", DAY],
        ["AAPL", "--date", "2024-13-01"],
        ["AAPL", "--date", "yesterday"],
        ["AAPL"],  # no --date
        ["AAPL", "--date", DAY, "--replay", "--evaluate"],
    ],
)
def test_bad_arguments_exit_2(args: list[str], tmp_path: Path) -> None:
    result = invoke(offline_env(tmp_path), *args)
    assert result.exit_code == 2  # type: ignore[attr-defined]


def test_replay_without_a_bundle_exits_2_and_says_so(fixtures: Path, tmp_path: Path) -> None:
    result = invoke(offline_env(tmp_path), "MSFT", *replay_args(fixtures, tmp_path / "o"))
    assert result.exit_code == 2  # type: ignore[attr-defined]
    assert "no recorded bundle for MSFT" in _plain(result.output)  # type: ignore[attr-defined]
    assert not (tmp_path / "o").exists()


def test_live_without_a_lake_exits_1(tmp_path: Path) -> None:
    result = invoke(offline_env(tmp_path), SYMBOL, "--date", DAY)
    assert result.exit_code == 1  # type: ignore[attr-defined]
    assert "No data lake" in _plain(result.output)  # type: ignore[attr-defined]


def test_a_replay_that_misses_the_cache_exits_1_and_publishes_nothing(
    fixtures: Path, tmp_path: Path
) -> None:
    shutil.copytree(fixtures.parent, tmp_path / "fx", symlinks=True)
    broken = tmp_path / "fx" / "recorded"
    (broken / NAME / "llm_cache.jsonl").write_text("", encoding="utf-8")
    out = tmp_path / "o"
    result = invoke(offline_env(tmp_path), SYMBOL, *replay_args(broken, out))
    text = _plain(result.output)  # type: ignore[attr-defined]
    assert result.exit_code == 1  # type: ignore[attr-defined]
    assert "CacheMiss" in text and "integrity" in text
    assert not (out / "thesis.json").exists()


# --- --evaluate ---------------------------------------------------------------------------------


@pytest.fixture
def live_lake(fixtures: Path, tmp_path: Path) -> Path:
    """A writable lake with AAPL's prices through 2024-05-01 (the bundle's Director slice)."""
    target = tmp_path / "live-lake"
    shutil.copytree(fixtures / NAME / "lake", target)
    return target


def publish(lake_root: Path, criteria: tuple[str, ...]) -> None:
    ThesisRegistry(get_database(Lake(lake_root))).publish(
        make_thesis(id=thesis_id(7), kill_criteria=criteria),
        entry_price=100.0,
        entry_day=AS_OF,
        review_due=None,
        run_id=None,
    )
    assert T0  # the helper module is imported for its clock constant only


def test_evaluate_invalidates_a_thesis_whose_kill_criterion_is_hit(live_lake: Path) -> None:
    publish(live_lake, ("price_below(100000)",))  # AAPL trades far below 100000
    env = {"ATLAS__DATA__LAKE_PATH": str(live_lake)}
    result = invoke(env, SYMBOL, "--date", DAY, "--evaluate")
    text = _plain(result.output)  # type: ignore[attr-defined]
    assert result.exit_code == 0, text  # type: ignore[attr-defined]
    assert "INVALIDATE" in text and "price_below(100000)" in text
    current = ThesisRegistry(get_database(Lake(live_lake))).current(SYMBOL)
    assert current is not None and current.status is ThesisStatus.INVALIDATED


def test_evaluate_leaves_a_healthy_thesis_active(live_lake: Path) -> None:
    publish(live_lake, ("price_below(1)",))
    result = invoke({"ATLAS__DATA__LAKE_PATH": str(live_lake)}, SYMBOL, "--date", DAY, "--evaluate")
    assert result.exit_code == 0  # type: ignore[attr-defined]
    current = ThesisRegistry(get_database(Lake(live_lake))).current(SYMBOL)
    assert current is not None and current.status is ThesisStatus.ACTIVE


def test_evaluate_without_a_thesis_exits_1(live_lake: Path) -> None:
    result = invoke({"ATLAS__DATA__LAKE_PATH": str(live_lake)}, SYMBOL, "--date", DAY, "--evaluate")
    assert result.exit_code == 1  # type: ignore[attr-defined]
    assert "No ACTIVE thesis" in _plain(result.output)  # type: ignore[attr-defined]


def test_evaluate_before_the_entry_day_exits_1(live_lake: Path) -> None:
    publish(live_lake, ("price_below(1)",))
    env = {"ATLAS__DATA__LAKE_PATH": str(live_lake)}
    result = invoke(env, SYMBOL, "--date", date(2024, 4, 30).isoformat(), "--evaluate")
    assert result.exit_code == 1  # type: ignore[attr-defined]
