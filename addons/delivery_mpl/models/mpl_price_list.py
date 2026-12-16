""" MPL list prices for private customers, in HUF, VAT included.

Source: Magyar Posta price list "Lapdíjszabás", domestic prices valid from 2026-08-03,
international extract valid from 2026-05-01. Contract prices replace them.

Each entry maps (basic service, delivery mode, price zone) to the VAT rate of the service
and to the price bands as (maximum weight in kg, price).
"""

MPL_PRICE_LIST_DATE = '2026-08-03'

INTERNATIONAL_WEIGHTS = [0.25, 0.5, 1, 1.5, 2, 3, 4, 5, 6, 7, 8, 9, 10]


def _international(prices):
    return list(zip(INTERNATIONAL_WEIGHTS, prices, strict=True))


MPL_PRICE_ZONES = {
    'hu': ['HU'],
    'at_de_nl': ['AT', 'DE', 'NL'],
    'it_es': ['IT', 'ES'],
    'cn_us_hk': ['CN', 'US', 'HK'],
}

MPL_LIST_PRICES = {
    # Domestic: MPL Business Parcel
    ('A_175_UZL', 'HA', 'hu'): (27, [(2, 3140), (5, 3460), (10, 3770), (20, 4610), (30, 6930), (31.5, 9660)]),
    ('A_175_UZL', 'PM', 'hu'): (27, [(30, 1570)]),
    ('A_175_UZL', 'PP', 'hu'): (27, [(20, 1570)]),
    ('A_175_UZL', 'CS', 'hu'): (27, [(20, 1570)]),
    # Domestic: MPL Postal Parcel (universal service, VAT exempt)
    ('A_177_MPC', 'HA', 'hu'): (0, [(2, 2735), (5, 3100), (10, 3285)]),
    ('A_177_MPC', 'PM', 'hu'): (0, [(2, 2735), (5, 3100), (10, 3285)]),
    # International: Austria, Germany, Netherlands
    ('A_121_CSG', 'HA', 'at_de_nl'): (0, _international(
        [10200, 10200, 10200, 10600, 10600, 11200, 11600, 12500, 12900, 13200, 14000, 14300, 14900])),
    ('A_125_HAR', 'HA', 'at_de_nl'): (27, _international(
        [9500, 9500, 9500, 9500, 9500, 11200, 11200, 11200, 13200, 13200, 13200, 13200, 13200])),
    ('A_13_EMS', 'HA', 'at_de_nl'): (27, _international(
        [14500, 14500, 14500, 14900, 14900, 16000, 16700, 17400, 18900, 19400, 20300, 20800, 21600])),
    # International: Italy, Spain
    ('A_121_CSG', 'HA', 'it_es'): (0, _international(
        [15100, 15100, 15100, 15700, 15700, 17100, 18300, 20000, 21100, 22500, 24200, 25300, 28000])),
    ('A_123_EUP', 'HA', 'it_es'): (27, _international(
        [15100, 15100, 15100, 15700, 15700, 17400, 18400, 20000, 21200, 22600, 24400, 25500, 28200])),
    ('A_13_EMS', 'HA', 'it_es'): (27, _international(
        [17000, 17000, 17000, 17900, 17900, 20200, 20500, 21200, 22600, 24900, 27900, 29300, 30800])),
    # International: China, USA, Hong Kong
    ('A_121_CSG', 'HA', 'cn_us_hk'): (0, _international(
        [21800, 21800, 21800, 22800, 22800, 24900, 26300, 28800, 30300, 32600, 35000, 36500, 40300])),
    ('A_122_ECS', 'HA', 'cn_us_hk'): (0, _international(
        [22500, 22500, 22500, 23400, 23400, 25700, 27300, 29500, 31200, 33800, 36000, 37700, 41800])),
    ('A_13_EMS', 'HA', 'cn_us_hk'): (0, _international(
        [24000, 24000, 24000, 25300, 25300, 27500, 29100, 31700, 33600, 36100, 38800, 40300, 44700])),
}
