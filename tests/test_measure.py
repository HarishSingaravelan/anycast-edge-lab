from edgelab.measure import summarize


def test_outage_runs_until_the_next_answer():
    times = [i / 100 for i in range(10)]
    r = summarize(times, [0, 1, 2, 6, 7, 9])  # 3, 4 and 5 lost, then 8
    assert (r["lost"], r["outage_ms"], r["recovered"]) == (4, 30, True)


def test_an_outage_that_never_ends_is_not_a_recovery():
    r = summarize([0, 0.01, 0.02], [0])
    assert not r["recovered"]
