from __future__ import annotations

import json
import struct
import tempfile
from pathlib import Path

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from rct_agent.models import ActionOutcome, HeadlessRunSummary, MapOverviewResult, PurchasableLandSummary
from rct_agent.runner import classify_scenario_outcome, parse_agy_cli_output
from rct_agent.scenarios import (
    SIDX_MAGIC,
    ScenarioInfo,
    ScenarioResolutionError,
    parse_scenarios_idx,
    resolve_scenario,
)

_SAFE_TEXT = st.text(
    alphabet=st.characters(min_codepoint=32, max_codepoint=126, blacklist_characters="/\\"),
    min_size=1,
    max_size=36,
).filter(lambda s: s.strip() != "")


def _pack_be_str(text: str) -> bytes:
    raw = text.encode("utf-8")
    return struct.pack(">H", len(raw)) + raw


def _build_sidx_bytes(names: list[str], sources: list[int]) -> bytes:
    header = bytearray(48)
    struct.pack_into("<IIBBH", header, 0, 48, SIDX_MAGIC, 4, 9, 9)
    struct.pack_into("<I", header, 40, len(names))

    body = bytearray()
    for idx, (name, src) in enumerate(zip(names, sources, strict=True)):
        body.extend(_pack_be_str(f"/virtual/sc_{idx}.sc6"))
        body.extend(struct.pack(">QBBhHBBqH", 1000 + idx, 0, src, idx, idx, 1, 1, 0, 500))
        body.extend(_pack_be_str(name))
        body.extend(_pack_be_str(name))
        body.extend(_pack_be_str(f"Details for {name}"))
    return bytes(header) + bytes(body)


@settings(max_examples=35)
@given(
    names=st.lists(_SAFE_TEXT, min_size=1, max_size=8, unique_by=lambda s: s.lower()),
    source_code=st.integers(min_value=0, max_value=8),
)
def test_sidx_binary_parser_roundtrips_arbitrary_catalogs(names: list[str], source_code: int) -> None:
    payload = _build_sidx_bytes(names, [source_code] * len(names))
    with tempfile.TemporaryDirectory() as td:
        idx_path = Path(td) / "scenarios.idx"
        idx_path.write_bytes(payload)
        parsed = parse_scenarios_idx(idx_path, require_exists=False)

    assert len(parsed) == len(names)
    assert [s.name for s in parsed] == [n.strip() for n in names]


@settings(max_examples=40)
@given(
    names=st.lists(
        st.text(alphabet="abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ ", min_size=4, max_size=24).filter(
            lambda s: len(s.strip()) >= 4
        ),
        min_size=1,
        max_size=6,
        unique_by=lambda s: s.strip().lower(),
    ),
    pick_idx=st.integers(min_value=0, max_value=10),
    pad_spaces=st.integers(min_value=0, max_value=3),
)
def test_resolve_scenario_exact_match_is_case_and_whitespace_invariant(
    names: list[str],
    pick_idx: int,
    pad_spaces: int,
) -> None:
    clean_names = [n.strip() for n in names]
    catalog = [
        ScenarioInfo(name=n, internal_name=n, path=f"/parks/{i}.sc6", source="rct2") for i, n in enumerate(clean_names)
    ]
    target = clean_names[pick_idx % len(clean_names)]
    query = (" " * pad_spaces) + target.swapcase() + (" " * pad_spaces)

    resolved = resolve_scenario(query, scenarios=catalog)
    assert resolved.name == target

    with pytest.raises(ScenarioResolutionError) as exc_info:
        resolve_scenario("zzzz_nonexistent_park_99999", scenarios=catalog)
    assert str(exc_info.value)


@settings(max_examples=40)
@given(
    conv_id=st.text(alphabet="abcdef0123456789-", min_size=4, max_size=24),
    response_text=st.text(min_size=0, max_size=120),
    duration=st.floats(min_value=0.0, max_value=3600.0, allow_nan=False, allow_infinity=False),
    prefix_noise=st.text(alphabet="abc123 \n", min_size=0, max_size=20),
)
def test_parse_agy_cli_output_handles_valid_json_with_noise(
    conv_id: str,
    response_text: str,
    duration: float,
    prefix_noise: str,
) -> None:
    raw_obj = {
        "conversation_id": conv_id,
        "status": "OK",
        "response": response_text,
        "duration_seconds": duration,
    }
    raw_stdout = f"{prefix_noise}\n{json.dumps(raw_obj)}\n"
    parsed, _report = parse_agy_cli_output(raw_stdout)
    assert parsed.conversation_id == conv_id
    assert parsed.response == response_text
    assert parsed.duration_seconds == pytest.approx(duration)


@given(status=st.one_of(st.none(), st.text(min_size=0, max_size=20)))
def test_classify_scenario_outcome_only_maps_terminal_states(status: str | None) -> None:
    outcome = classify_scenario_outcome(status)
    if status == "completed":
        assert outcome == "won"
    elif status == "failed":
        assert outcome == "lost"
    else:
        assert outcome is None


@given(
    width=st.integers(min_value=16, max_value=256),
    height=st.integers(min_value=16, max_value=256),
    land_price=st.integers(min_value=0, max_value=5000),
    tiles=st.integers(min_value=1, max_value=400),
)
def test_pydantic_models_roundtrip_json_cleanly(width: int, height: int, land_price: int, tiles: int) -> None:
    overview = MapOverviewResult(
        width=width,
        height=height,
        land_price=land_price,
        land_for_sale=PurchasableLandSummary(min_x=1, min_y=1, max_x=10, max_y=10, tile_count=tiles),
        num_rides=3,
        num_guests=120,
        num_staff=4,
        num_litter=0,
    )
    reloaded = MapOverviewResult.model_validate_json(overview.model_dump_json())
    assert reloaded == overview

    outcome = ActionOutcome(ok=True, cost=land_price)
    assert ActionOutcome.model_validate_json(outcome.model_dump_json()) == outcome

    summary = HeadlessRunSummary(
        scenario_name="Test Park",
        scenario_path="/tmp/test.sc6",
        outcome="won",
        scenario_status="completed",
        turns=5,
        elapsed_seconds=12.5,
    )
    assert HeadlessRunSummary.model_validate_json(summary.model_dump_json()).outcome == "won"
