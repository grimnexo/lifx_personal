"""Device-independent starter patterns and presets. Importing is non-destructive."""

def step(h, s, b, k=3500, seconds=8):
    return dict(h=h, s=s, b=b, k=k, seconds=seconds)


def pattern(key, name, steps):
    return dict(id='standard-pattern-' + key, name=name, steps=steps)


def preset(key, name, h, s, b, k=3500, power='keep'):
    return dict(id='standard-preset-' + key, name=name, h=h, s=s, b=b, k=k, power=power)


STANDARD_PATTERNS = [
    pattern('sunset', 'Sunset', [step(15, 90, 55, seconds=12), step(35, 85, 45, seconds=12), step(310, 70, 30, seconds=12)]),
    pattern('aurora', 'Aurora', [step(160, 85, 45), step(205, 90, 50), step(275, 80, 40), step(135, 85, 45)]),
    pattern('ocean', 'Ocean Drift', [step(190, 85, 35, seconds=10), step(220, 90, 45, seconds=10), step(175, 70, 35, seconds=10)]),
    pattern('ember', 'Ember Glow', [step(18, 95, 35, seconds=6), step(35, 90, 55, seconds=6), step(8, 95, 40, seconds=6)]),
    pattern('rainbow', 'Rainbow Cycle', [step(h, 85, 55, seconds=6) for h in range(0, 360, 60)]),
    pattern('twilight', 'Twilight', [step(260, 70, 25, seconds=12), step(210, 80, 20, seconds=12), step(295, 65, 25, seconds=12)]),
    pattern('candle', 'Candle Glow', [step(0, 0, b, k=2000, seconds=4) for b in (28, 35, 25, 32)]),
    pattern('daylight', 'Daylight Drift', [step(0, 0, 65, k=k, seconds=15) for k in (3500, 4500, 5500, 4500)]),
]

STANDARD_PRESETS = [
    preset('candle', 'Candlelight', 0, 0, 25, 2000),
    preset('warm', 'Warm White', 0, 0, 70, 2700),
    preset('neutral', 'Neutral White', 0, 0, 80, 4000),
    preset('daylight', 'Daylight', 0, 0, 90, 5000),
    preset('cool', 'Cool White', 0, 0, 85, 6500),
    preset('night', 'Night Light', 0, 0, 8, 2200),
    preset('reading', 'Reading', 0, 0, 85, 3500),
    preset('movie', 'Movie Night', 240, 75, 12),
    preset('amber', 'Amber', 35, 100, 60),
    preset('red', 'Red', 0, 100, 60),
    preset('green', 'Emerald', 145, 95, 60),
    preset('blue', 'Ocean Blue', 210, 100, 60),
    preset('purple', 'Violet', 275, 90, 55),
    preset('pink', 'Rose', 330, 85, 55),
]


def merge_starters(existing, starters):
    """Keep custom and edited records; only add missing IDs/names."""
    from copy import deepcopy
    ids = {item.get('id') for item in existing}
    names = {str(item.get('name', '')).strip().casefold() for item in existing}
    return list(existing) + [deepcopy(item) for item in starters
                             if item['id'] not in ids and item['name'].casefold() not in names]
