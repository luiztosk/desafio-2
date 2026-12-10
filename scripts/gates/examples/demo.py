def identity(x):
    return x


def is_negative(x):
    if x < 0:
        return True
    return False


def classify(x):
    if x < 0:
        return "neg"
    if x == 0:
        return "zero"
    return "pos"


def tiered(value):
    if value < 10:
        return 1
    if value < 20:
        return 2
    if value < 30:
        return 3
    return 4
