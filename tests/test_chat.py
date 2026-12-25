from zerodive.agent import Turn, remember
from zerodive.overlay import _overlap, edge_point, place_label

SCREEN = (0, 0, 1920, 1040)


def test_memory_keeps_order_and_recent_steps():
    text = remember([Turn("open notes", "done", "opened", ['open "notes" -> ok']), Turn("type hi", "done", "typed", ["type -> ok"])])
    assert text.index("open notes") < text.index("type hi")
    assert "Steps: type -> ok" in text


def test_memory_stays_small_and_keeps_the_newest():
    chat = [Turn(f"task {i} " + "x" * 300, "done", "y" * 300, ["z" * 100] * 10) for i in range(2000)]
    text = remember(chat)
    assert len(text) < 365_000 and "task 1999" in text and "task 0 " not in text


def test_a_long_evening_is_remembered_completely():
    chat = [Turn(f"task {i} " + "x" * 300, "done", f"answer {i}", [f"step {i}.{n}" for n in range(40)]) for i in range(200)]
    text = remember(chat)
    assert all(f"task {i} " in text and f"step {i}.0" in text and f"step {i}.39" in text for i in range(200))
    assert remember(chat[:100]) == text[:len(remember(chat[:100]))]      # it only grows at the end


def test_label_is_on_screen_and_off_the_control():
    for box in [(0, 0, 40, 30), (1880, 0, 1920, 30), (0, 1000, 60, 1040), (1850, 1000, 1920, 1040), (900, 500, 960, 530), (0, 0, 1920, 60)]:
        spot = place_label(box, (300, 80), SCREEN, [])
        assert spot[0] >= 0 and spot[1] >= 0 and spot[2] <= 1920 and spot[3] <= 1040
        assert _overlap(spot, box) == 0


def test_labels_do_not_cover_each_other():
    boxes, taken = [(100, 100 + 40 * i, 180, 130 + 40 * i) for i in range(5)], []
    taken = list(boxes)
    for b in boxes:
        spot = place_label(b, (200, 50), SCREEN, taken)
        assert all(_overlap(spot, t) == 0 for t in taken)
        taken.append(spot)


def test_arrow_touches_the_edge():
    assert edge_point((100, 100, 200, 140), (400, 120)) == (200, 120)
