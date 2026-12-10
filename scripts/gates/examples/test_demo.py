from demo import classify, identity, is_negative, tiered


def test_identity_fully_covered():
    assert identity(5) == 5


def test_is_negative_fully_covered():
    assert is_negative(-1) is True
    assert is_negative(5) is False


def test_classify_fully_covered():
    assert classify(-1) == "neg"
    assert classify(0) == "zero"
    assert classify(5) == "pos"


def test_tiered_partial_coverage():
    assert tiered(5) == 1
