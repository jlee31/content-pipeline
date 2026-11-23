import numpy as np

from storypipe import scan

# (moment peak, red keyframe times) of the 5 WASTED/FAILED screens in the 3h recording, plus the cop chase
DEATHS = {3857: [3848.5, 3850.5], 4098: [4092.4], 4255: [4249.9], 4518: [4509.0], 7690: [7678.9, 7680.9]}


def series(red_times, n=12000):
    pts = np.arange(0.5, n, 2.0)  # a keyframe every 2s
    red = np.zeros(len(pts))
    for t in red_times:
        red[np.abs(pts - t).argmin()] = 0.3
    return pts, red


def moment(peak):
    return {"peak": peak, "start": peak - 10, "end": peak + 10, "score": 5.0}


def test_death_moments_get_leadin_window_and_kind():
    pts, red = series([t for ts in DEATHS.values() for t in ts])
    ms = [moment(p) for p in DEATHS]
    scan.tag_deaths(ms, pts, red, duration=11529)
    for m in ms:
        assert m["kind"] == "death"
        assert m["end"] - m["start"] == 36
    canal = next(m for m in ms if m["peak"] == 4518)
    assert canal["start"] <= 4480 <= canal["end"]  # 1:14:40 canal drop is inside the 1:15:10 death window


def test_non_death_moments_untouched():
    pts, red = series([4509.0])
    ms = [moment(5000), moment(10746)]
    scan.tag_deaths(ms, pts, red, duration=11529)
    assert all("kind" not in m for m in ms)
    assert ms[0]["start"] == 4990 and ms[1]["end"] == 10756


def test_death_window_clamped_to_recording():
    pts, red = series([5.0, 7.0])
    (m,) = [moment(12)]
    scan.tag_deaths([m], pts, red, duration=20)
    assert m["start"] == 0 and m["end"] == 10
