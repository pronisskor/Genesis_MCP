from fractions import Fraction


def output_times(duration, fps):
    """Yield rational presentation times without accumulating rounding error."""
    duration, fps = Fraction(str(duration)), Fraction(str(fps))
    if duration <= 0 or fps <= 0:
        raise ValueError('영상 길이와 FPS는 양수여야 합니다.')
    index = 0
    while index / fps < duration:
        yield index / fps
        index += 1
