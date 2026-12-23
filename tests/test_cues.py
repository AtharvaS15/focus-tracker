from focustracker.cues import Detection, GapFiller, Interpreter, find_resting
from focustracker.model import US

REST = (0.1, 0.7, 0.1, 0.15)
HELD = (0.5, 0.4, 0.12, 0.2)
FACE = ((0.4, 0.2, 0.2, 0.3), 0.9)


def test_resting_phone_is_ignored_until_it_moves():
    samples = [Detection([FACE], [((0.1 + i % 2 * .005, 0.7, 0.1, 0.15), .5)] if i % 3 else []) for i in range(12)]
    samples[4].phones.append((HELD, .5))                 # one stray detection is not a resting phone
    i = Interpreter()
    i.resting = find_resting(samples)
    assert len(i.resting) == 1
    assert i.read(Detection([FACE], [(REST, .9)])) == (True, False)
    assert i.read(Detection([FACE], [(REST, .9), (HELD, .6)])) == (True, True)
    assert find_resting([]) == []


def test_working_area_confidence_and_hysteresis():
    i = Interpreter(.45)
    i.area = (0, 0, .4, 1)
    assert i.read(Detection([FACE], [(HELD, .9)]))[1] is False
    i.area = (0, 0, 1, 1)
    assert [i.read(Detection([FACE], [(HELD, c)]))[1] for c in (.4, .5, .4, .3, .4)] == [
        False, True, True, False, False]


def test_person_counts_only_if_allowed():
    d = Detection(persons=[((0, 0, 1, 1), .8)])
    assert Interpreter().read(d)[0] is False
    assert Interpreter(accept_person=True).read(d)[0] is True


def test_gap_filler():
    f, out = GapFiller(), []
    for n in range(20):                                  # 3 Hz: phone 0-9, one-sample gap at 4
        out += f.push(n * US // 3, True, n < 10 and n != 4)
    phone = [p for _, _, p in out]
    assert phone[:10] == [True] * 10 and not any(phone[10:])
    assert [t for t, *_ in out] == [n * US // 3 for n in range(20)]   # original timestamps
    f, out = GapFiller(), []
    for n in range(12):                                  # a two-second gap is real
        out += f.push(n * US // 3, not 3 <= n < 9, False)
    out += f.flush()
    assert [face for _, face, _ in out] == [True] * 3 + [False] * 6 + [True] * 3
