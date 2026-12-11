"""Static invariants for the v10 source reconstruction."""
from pathlib import Path
import ast

COG = Path(__file__).parents[1] / "fnaf" / "cog.py"
SOURCE = COG.read_text(encoding="utf-8")
AST = ast.parse(SOURCE)

def test_no_seventh_fixed_ai_profile():
    assert '7: {"Bonnie": 20' not in SOURCE

def test_freddy_route_has_east_corner_terminal_state():
    assert 'FREDDY_ROUTE = ("1A", "1B", "7", "6", "4A", "4B")' in SOURCE

def test_five_nights_sixth_and_custom_modes_are_present():
    assert '"6th Night"' in SOURCE
    assert '"7th Night / Custom"' in SOURCE
    assert 'Choose each AI level from 0–20.' in SOURCE

def test_light_pulses_are_short():
    assert 'stamp + 1.35' in SOURCE

def test_source_parses():
    assert AST is not None
