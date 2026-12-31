"""Estimated exhaust emissions of a petrol car. For comparing routes only.

Source: Department for Transport (UK), TAG Data Book v2.04, December 2026, tables
A 1.3.8 (fuel) and A 3.3 (emissions per litre), Open Government Licence v3.0. Both
values describe the average petrol car in the United Kingdom in 2015.
"""

VEHICLE = "Average petrol car"
SOURCE = "TAG Data Book v2.04, UK Department for Transport"
SOURCE_URL = "https://www.gov.uk/government/publications/tag-data-book"
SOURCE_LICENCE = "Open Government Licence v3.0"

# Litres per kilometre = a / v + b + c * v + d * v^2 with v in km/h
A = 0.451946800001013
B = 9.60460259877735e-2
C = -1.09407813560881e-3
D = 7.24599146112666e-6
SPEED_RANGE_KMH = (10, 130)
GRAMS_PER_LITRE = 2229.0632252987

# a / v is fuel per kilometre that depends on time alone, so a is litres per hour. The
# same rate is used for time lost at junctions.
IDLE_GRAMS_PER_SECOND = A * GRAMS_PER_LITRE / 3600


def get_grams_per_metre(speed_kmh: float) -> float:
    """CO2 equivalent at a steady speed. Speeds outside the curve use its limits."""
    lowest, highest = SPEED_RANGE_KMH
    v = min(max(speed_kmh, lowest), highest)
    return (A / v + B + C * v + D * v**2) * GRAMS_PER_LITRE / 1000
