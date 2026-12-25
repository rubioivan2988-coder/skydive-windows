"""Tests for typed action parsing, coordinate clamping, and streaming NDJSON assembly."""

from skydive.models.actions import (
    AnnotateAction,
    AskConfirmAction,
    ClearAnnotationsAction,
    ClickAction,
    DoneAction,
    DragAction,
    HotkeyAction,
    MoveAction,
    OpenTargetAction,
    PressKeyAction,
    SayAction,
    ScrollAction,
    StreamingActionParser,
    TypeTextAction,
    WaitAction,
    clamp_coord,
    parse_action_line,
)


def test_clamp_coord_bounds_and_invalid():
    assert clamp_coord(-50) == 0
    assert clamp_coord(1500) == 1000
    assert clamp_coord(499.6) == 500
    assert clamp_coord("bad", default=250) == 250
    assert clamp_coord(float("nan"), default=100) == 100


def test_parse_all_action_types():
    samples = [
        ('{"action":"say","text":"Hola mundo"}', SayAction),
        ('{"action":"annotate","shape":"arrow","x":100,"y":200,"x2":800,"y2":700,"label":"Clic","color":"#22c55e"}', AnnotateAction),
        ('{"action":"clear_annotations"}', ClearAnnotationsAction),
        ('{"action":"click","x":1200,"y":-10,"button":"right","clicks":2,"label":"Guardar"}', ClickAction),
        ('{"action":"move","x":300,"y":400}', MoveAction),
        ('{"action":"drag","x1":10,"y1":20,"x2":500,"y2":600}', DragAction),
        ('{"action":"scroll","x":500,"y":500,"dy":-6}', ScrollAction),
        ('{"action":"type_text","text":"España ñandú ¿qué?","press_enter":true}', TypeTextAction),
        ('{"action":"press_key","key":"Enter"}', PressKeyAction),
        ('{"action":"hotkey","keys":["ctrl","shift","t"]}', HotkeyAction),
        ('{"action":"open_target","target":"notepad"}', OpenTargetAction),
        ('{"action":"wait","ms":800}', WaitAction),
        ('{"action":"ask_confirm","reason":"Confirmar pago"}', AskConfirmAction),
        ('{"action":"done","summary":"Completado"}', DoneAction),
    ]
    for line, expected_cls in samples:
        act = parse_action_line(line)
        assert isinstance(act, expected_cls), f"Failed for {line}: got {act}"

    click = parse_action_line('{"action":"click","x":1200,"y":-10}')
    assert isinstance(click, ClickAction)
    assert (click.x, click.y) == (1000, 0)


def test_parse_action_with_code_fences_and_aliases():
    line = '```json\n{"action":"double_click","x":250,"y":350}\n```'
    act = parse_action_line(line)
    assert isinstance(act, ClickAction)
    assert act.clicks == 2

    hk = parse_action_line('{"action":"shortcut","keys":"ctrl + alt + t"}')
    assert isinstance(hk, HotkeyAction)
    assert hk.keys == ("ctrl", "alt", "t")


def test_streaming_parser_chunked_assembly():
    parser = StreamingActionParser()
    chunks = [
        "```json\n",
        '{"action":"say","text":"Abr',
        'iendo bloc de notas {ahora}"}\n{"action":"open',
        '_target","target":"notepad"}\n',
        '{"action":"click","x":500,',
        '"y":300,"label":"Editor"}',
        "\n```\n",
    ]
    collected = []
    for ch in chunks:
        collected.extend(parser.feed(ch))
    collected.extend(parser.flush())

    assert len(collected) == 3
    assert isinstance(collected[0], SayAction)
    assert "{ahora}" in collected[0].text
    assert isinstance(collected[1], OpenTargetAction)
    assert isinstance(collected[2], ClickAction)
    assert (collected[2].x, collected[2].y) == (500, 300)
