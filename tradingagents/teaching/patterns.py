"""Pattern library for students: candlesticks, chart patterns, indicator signals, options strategies.

Fixed teaching content, no LLM calls and no market data. The scanner in webapp/patterns.py finds the
first three families on real prices; its rules follow the "spot" lines here, and the tests run every
diagram below through it so the lesson and the detector can't drift apart.

Diagrams are drawn for the bullish version only. A bearish twin is the same picture upside down.
"""

import math

FAMILIES = [
    {"id": "candlestick", "name": "Candlestick patterns", "intro": "One to five day shapes. Quick to form, easy to over-read."},
    {"id": "chart", "name": "Chart patterns", "intro": "Shapes built over weeks or months. They count only once the price breaks out."},
    {"id": "indicator", "name": "Indicator signals", "intro": "Calculated from price and volume, so there is no eyeballing."},
    {"id": "options", "name": "Options strategies", "intro": "Lessons only: the app has no options data and can't trade them."},
]

RISK = {
    "candlestick": ["Never act on the shape alone: use it with the trend and a nearby support or resistance level",
                    "Decide how much you can lose before you buy, and size the trade from that"],
    "chart": ["Measure from entry to the stop first; if that loss is too big, buy fewer shares",
              "Breakouts often fail, so expect several small losses for each good win"],
    "indicator": ["Signals repeat and overlap: three indicators built from the same prices are not three opinions",
                  "Use a stop-loss, because an indicator can stay extreme for weeks"],
    "options": ["One contract covers 100 shares, so multiply every per-share number by 100",
                "Options expire: you can be right about direction and still lose by being late",
                "Sold (short) options can be assigned before expiry"],
}

_CANDLE_ACT = {
    "bullish": ["Wait for confirmation: a later close above the pattern's highest price"],
    "bearish": ["If you own the stock, consider selling or raising your stop after a close below the pattern's lowest price",
                "If you don't own it, hold off buying"],
    "neutral": ["Do nothing yet: wait to see which side of the pattern the price closes beyond"],
}
_CANDLE_WRONG = {
    "bullish": ["A close below the pattern's lowest price"],
    "bearish": ["A close above the pattern's highest price"],
    "neutral": ["There is no trade to be wrong about until the price picks a side"],
}

# Lead-in candles that put a diagram in a downtrend or an uptrend: [open, high, low, close].
_DOWN = [[70, 71, 65, 66], [66, 67, 61, 62], [62, 63, 57, 58], [58, 59, 53, 54]]
_UP = [[34, 39, 33, 38], [38, 43, 37, 42], [42, 47, 41, 46], [46, 51, 45, 50]]


def _candles(lead, *bars):
    return {"type": "candles", "bars": [*lead, *map(list, bars)], "from": len(lead)}


def _line(points, *guides):
    """Points are [x, price]; guides are [x1, price1, x2, price2] drawn dashed."""
    return {"type": "line", "points": [list(p) for p in points], "guides": [list(g) for g in guides]}


def flip(diagram):
    """The same diagram upside down (prices are on a 0-100 scale)."""
    if diagram["type"] == "candles":
        return {**diagram, "bars": [[100 - o, 100 - lo, 100 - h, 100 - c] for o, h, lo, c in diagram["bars"]]}
    return {**diagram, "points": [[x, 100 - y] for x, y in diagram["points"]],
            "guides": [[a, 100 - b, c, 100 - d] for a, b, c, d in diagram["guides"]]}


def _candle(id, name, bias, level, days, summary, spot, fails, diagram):
    return {"id": id, "name": name, "family": "candlestick", "bias": bias, "difficulty": level,
            "timeframe": "1 day" if days == 1 else f"{days} days", "summary": summary, "spot": spot,
            "act": _CANDLE_ACT[bias], "wrong": _CANDLE_WRONG[bias], "fails": fails, "diagram": diagram}


_DOJI = _candles(_UP, [50, 54, 46, 50.2])
_SPIN = _candles(_UP, [49, 54, 46, 50.6])
_DRAGON = _candles(_DOWN, [54, 54.3, 46, 54.2])
_HAMMER = _candles(_DOWN, [52, 53.4, 45, 53])
_INV_HAMMER = _candles(_DOWN, [51, 59, 50.6, 52.3])
_MARU = _candles(_UP[:3], [46, 55.2, 45.9, 55])
_ENGULF = _candles(_DOWN, [54, 54.8, 51, 52], [51, 57, 50.5, 56])
_HARAMI = _candles(_DOWN, [54, 54.8, 46.5, 47], [48.5, 51, 48, 50.5])
_PIERCE = _candles(_DOWN, [54, 54.8, 46.5, 47], [45.5, 53, 45, 52])
_TWEEZER = _candles(_DOWN, [54, 54.8, 48, 49], [49.5, 53, 48.1, 52.5])
_STAR = _candles(_DOWN, [54, 54.8, 46.5, 47], [45.5, 47, 43.5, 46], [47, 54, 46.5, 53])
_SOLDIERS = _candles(_DOWN, [54, 58.6, 53.5, 58], [56.5, 61.6, 56, 61], [59.5, 64.6, 59, 64])
_INSIDE = _candles(_DOWN, [54, 54.8, 46.5, 47], [48.5, 51, 48, 50.5], [50.5, 56, 50, 55.5])
_METHODS = _candles(_UP, [50, 59, 49.5, 58.5], [57.5, 58, 55, 56], [56, 57, 53.5, 54.5], [54.5, 55.5, 52, 53], [53.5, 61, 53, 60.5])

CANDLESTICKS = [
    _candle("doji", "Doji", "neutral", "Beginner", 1,
            "The day opens and closes at almost the same price. Buyers and sellers fought to a draw.",
            ["The body is at most a tenth of the day's full range", "There is a wick on both sides"],
            "Quiet, sideways markets are full of doji. There they mean nothing.", _DOJI),
    _candle("spinning-top", "Spinning top", "neutral", "Beginner", 1,
            "A small body with long wicks on both sides: lots of movement, little progress.",
            ["The body is between a tenth and 30% of the day's range", "Each wick is at least 30% of the range"],
            "It is one of the most common candles, so on its own it carries very little information.", _SPIN),
    _candle("dragonfly-doji", "Dragonfly doji", "bullish", "Beginner", 1,
            "Sellers pushed the price far down, then buyers brought it all the way back by the close.",
            ["It follows a decline", "Open and close are nearly equal, at the top of the day's range",
             "The lower wick is most of the candle"],
            "In a strong decline, one recovery day is often just a pause.", _DRAGON),
    _candle("gravestone-doji", "Gravestone doji", "bearish", "Beginner", 1,
            "Buyers pushed the price far up, then lost the entire gain by the close.",
            ["It follows a rise", "Open and close are nearly equal, at the bottom of the day's range",
             "The upper wick is most of the candle"],
            "In a strong uptrend the price often makes a new high within days anyway.", flip(_DRAGON)),
    _candle("hammer", "Hammer", "bullish", "Beginner", 1,
            "After a fall, the price drops sharply during the day but closes near the top.",
            ["It follows a decline", "The lower wick is at least twice the body", "There is almost no upper wick"],
            "Falling markets print many hammers on the way down. Most are not the bottom.", _HAMMER),
    _candle("shooting-star", "Shooting star", "bearish", "Beginner", 1,
            "After a rise, the price jumps during the day but closes back near the bottom.",
            ["It follows a rise", "The upper wick is at least twice the body", "There is almost no lower wick"],
            "Strong stocks can ignore several shooting stars in a row.", flip(_HAMMER)),
    _candle("inverted-hammer", "Inverted hammer", "bullish", "Intermediate", 1,
            "After a fall, buyers push the price up during the day but can't hold it. A first, weak sign of interest.",
            ["It follows a decline", "The upper wick is at least twice the body", "There is almost no lower wick"],
            "Buyers failed to hold the gain, so without a strong next day it is a sign of weakness.", _INV_HAMMER),
    _candle("hanging-man", "Hanging man", "bearish", "Intermediate", 1,
            "A hammer shape that appears after a rise: sellers showed up in force for part of the day.",
            ["It follows a rise", "The lower wick is at least twice the body", "There is almost no upper wick"],
            "Buyers did win the day back, so many hanging men are followed by more gains.", flip(_INV_HAMMER)),
    _candle("bullish-marubozu", "Bullish marubozu", "bullish", "Beginner", 1,
            "A big up day with almost no wicks: buyers were in control from open to close.",
            ["The body is at least 90% of the day's range", "The body is at least 1.5 times the recent average"],
            "After a long run it can be the last burst of buying rather than the start of a move.", _MARU),
    _candle("bearish-marubozu", "Bearish marubozu", "bearish", "Beginner", 1,
            "A big down day with almost no wicks: sellers were in control from open to close.",
            ["The body is at least 90% of the day's range", "The body is at least 1.5 times the recent average"],
            "After a long fall it can mark panic selling, which is often followed by a bounce.", flip(_MARU)),
    _candle("bullish-engulfing", "Bullish engulfing", "bullish", "Beginner", 2,
            "An up day whose body completely covers the previous down day's body.",
            ["It follows a decline", "Day one closes down, day two closes up",
             "Day two opens at or below day one's close and closes at or above its open"],
            "In choppy, sideways prices these appear constantly and lead nowhere.", _ENGULF),
    _candle("bearish-engulfing", "Bearish engulfing", "bearish", "Beginner", 2,
            "A down day whose body completely covers the previous up day's body.",
            ["It follows a rise", "Day one closes up, day two closes down",
             "Day two opens at or above day one's close and closes at or below its open"],
            "One bad day in a healthy uptrend is normal and usually gets bought.", flip(_ENGULF)),
    _candle("bullish-harami", "Bullish harami", "bullish", "Intermediate", 2,
            "A small up day that fits inside the body of a big down day: the selling has slowed.",
            ["It follows a decline", "Day one is a large down day",
             "Day two closes up, with a body inside day one's and at most half its size"],
            "Slower selling is not buying. The decline often resumes.", _HARAMI),
    _candle("bearish-harami", "Bearish harami", "bearish", "Intermediate", 2,
            "A small down day that fits inside the body of a big up day: the buying has slowed.",
            ["It follows a rise", "Day one is a large up day",
             "Day two closes down, with a body inside day one's and at most half its size"],
            "A rest day after a big gain is normal in an uptrend.", flip(_HARAMI)),
    _candle("piercing-line", "Piercing line", "bullish", "Intermediate", 2,
            "The price opens below a big down day's close, then recovers more than half of that day's loss.",
            ["It follows a decline", "Day one is a large down day",
             "Day two opens below day one's close and closes above the middle of its body, but not above its open"],
            "It is weaker than an engulfing pattern, because sellers still hold part of day one.", _PIERCE),
    _candle("dark-cloud-cover", "Dark cloud cover", "bearish", "Intermediate", 2,
            "The price opens above a big up day's close, then gives back more than half of that day's gain.",
            ["It follows a rise", "Day one is a large up day",
             "Day two opens above day one's close and closes below the middle of its body, but not below its open"],
            "It is weaker than an engulfing pattern, because buyers still hold part of day one.", flip(_PIERCE)),
    _candle("tweezer-bottom", "Tweezer bottom", "bullish", "Intermediate", 2,
            "Two days in a row stop falling at almost exactly the same low.",
            ["It follows a decline", "Day one closes down, day two closes up", "The two lows are nearly identical"],
            "Two days is a short test of a price level. It breaks easily.", _TWEEZER),
    _candle("tweezer-top", "Tweezer top", "bearish", "Intermediate", 2,
            "Two days in a row stop rising at almost exactly the same high.",
            ["It follows a rise", "Day one closes up, day two closes down", "The two highs are nearly identical"],
            "Two days is a short test of a price level. It breaks easily.", flip(_TWEEZER)),
    _candle("morning-star", "Morning star", "bullish", "Intermediate", 3,
            "A big down day, a small undecided day, then a strong up day: selling, pause, buying.",
            ["It follows a decline", "Day one is a large down day", "Day two has a small body near or below day one's close",
             "Day three closes up, above the middle of day one's body"],
            "By the third day much of the bounce has already happened, so the stop is far away.", _STAR),
    _candle("evening-star", "Evening star", "bearish", "Intermediate", 3,
            "A big up day, a small undecided day, then a strong down day: buying, pause, selling.",
            ["It follows a rise", "Day one is a large up day", "Day two has a small body near or above day one's close",
             "Day three closes down, below the middle of day one's body"],
            "In strong uptrends it often marks a short dip instead of the top.", flip(_STAR)),
    _candle("three-white-soldiers", "Three white soldiers", "bullish", "Intermediate", 3,
            "Three solid up days in a row, each closing higher.",
            ["Three up days with good-sized bodies", "Each opens inside the previous body and closes higher",
             "Upper wicks are short"],
            "After three big days the stock may be stretched and due for a pullback.", _SOLDIERS),
    _candle("three-black-crows", "Three black crows", "bearish", "Intermediate", 3,
            "Three solid down days in a row, each closing lower.",
            ["Three down days with good-sized bodies", "Each opens inside the previous body and closes lower",
             "Lower wicks are short"],
            "After three big down days a bounce is common, so selling here can be selling the low.", flip(_SOLDIERS)),
    _candle("three-inside-up", "Three inside up", "bullish", "Advanced", 3,
            "A bullish harami followed by the confirmation day: the third close clears day one's open.",
            ["Days one and two form a bullish harami", "Day three closes up, above day one's open"],
            "Confirmation costs you a worse price, and sideways markets still fake it.", _INSIDE),
    _candle("three-inside-down", "Three inside down", "bearish", "Advanced", 3,
            "A bearish harami followed by the confirmation day: the third close drops below day one's open.",
            ["Days one and two form a bearish harami", "Day three closes down, below day one's open"],
            "Confirmation comes late, and strong uptrends often recover from it.", flip(_INSIDE)),
    _candle("rising-three-methods", "Rising three methods", "bullish", "Advanced", 5,
            "A big up day, three small resting days inside its range, then another big up day.",
            ["It follows a rise", "Day one is a large up day", "The next three days stay inside day one's range with smaller bodies",
             "Day five closes up, above day one's close"],
            "It is rare, so you will seldom have enough past examples to judge it.", _METHODS),
    _candle("falling-three-methods", "Falling three methods", "bearish", "Advanced", 5,
            "A big down day, three small resting days inside its range, then another big down day.",
            ["It follows a decline", "Day one is a large down day", "The next three days stay inside day one's range with smaller bodies",
             "Day five closes down, below day one's close"],
            "It is rare, so you will seldom have enough past examples to judge it.", flip(_METHODS)),
]


def _shape(id, name, bias, level, summary, spot, wrong, fails, diagram, target="the height of the pattern"):
    side = "above" if bias == "bullish" else "below"
    act = ([f"Buy only after a daily close {side} the breakout level",
            f"A common target is {target}, added to the breakout price"] if bias == "bullish" else
           [f"If you own the stock, consider selling after a daily close {side} the breakdown level",
            f"A common downside estimate is {target}, subtracted from the breakdown price"])
    return {"id": id, "name": name, "family": "chart", "bias": bias, "difficulty": level,
            "timeframe": "Weeks to months", "summary": summary, "spot": spot, "act": act,
            "wrong": wrong, "fails": fails, "diagram": diagram}


# x is in trading days, so the tests can turn each line into daily bars.
_DOUBLE = _line([(0, 85), (20, 30), (35, 55), (50, 31), (66, 66)], (20, 55, 66, 55))
_TRIPLE = _line([(0, 85), (20, 30), (32, 55), (44, 31), (56, 54), (68, 30), (84, 66)], (20, 55, 84, 55))
_HS = _line([(0, 85), (18, 40), (30, 57), (45, 20), (60, 57), (72, 40), (88, 70)], (30, 57, 88, 57))
_TRIANGLE = _line([(0, 25), (18, 60), (30, 35), (44, 60), (54, 47), (66, 76)], (18, 60, 66, 60), (30, 35, 58, 49))
_SYMM = _line([(0, 20), (18, 72), (32, 32), (46, 62), (58, 44), (70, 78)], (18, 72, 66, 55), (32, 32, 64, 47))
_WEDGE = _line([(0, 92), (14, 48), (24, 70), (40, 34), (50, 50), (62, 26), (76, 62)], (24, 70, 68, 35), (14, 48, 68, 23))
_RECT = _line([(0, 20), (18, 62), (30, 40), (42, 62), (54, 40), (70, 78)], (18, 62, 70, 62), (30, 40, 58, 40))
_FLAG = _line([(0, 30), (12, 30), (20, 72), (30, 60), (36, 82)], (20, 72, 36, 72))
_CUP = _line([(0, 45), (20, 80), (30, 66), (40, 58), (55, 56), (70, 60), (80, 68), (90, 80), (100, 73), (108, 90)], (20, 80, 108, 80))

CHART_PATTERNS = [
    _shape("double-bottom", "Double bottom", "bullish", "Beginner",
           "The price falls to the same low twice and holds both times, making a W.",
           ["It follows a decline", "Two lows at about the same price, at least two weeks apart",
            "The breakout level is the peak between the two lows"],
           ["A close back below the two lows; many traders exit sooner, on a close back under the breakout level"],
           "In a long bear market the second low often breaks. Before the breakout it is only a guess.", _DOUBLE),
    _shape("double-top", "Double top", "bearish", "Beginner",
           "The price rises to the same high twice and fails both times, making an M.",
           ["It follows a rise", "Two highs at about the same price, at least two weeks apart",
            "The breakdown level is the dip between the two highs"],
           ["A close back above the two highs"],
           "Strong stocks often pause at an old high and then go through it.", flip(_DOUBLE)),
    _shape("triple-bottom", "Triple bottom", "bullish", "Intermediate",
           "Three lows at about the same price. Sellers tried three times and ran out.",
           ["Three lows at about the same price", "The breakout level is the higher of the two peaks between them"],
           ["A close below the three lows"],
           "Each test of a level can also wear it down. A third test sometimes breaks it.", _TRIPLE),
    _shape("triple-top", "Triple top", "bearish", "Intermediate",
           "Three highs at about the same price. Buyers tried three times and ran out.",
           ["Three highs at about the same price", "The breakdown level is the lower of the two dips between them"],
           ["A close above the three highs"],
           "It looks just like a range that is about to break upward until the breakdown happens.", flip(_TRIPLE)),
    _shape("inverse-head-and-shoulders", "Inverse head and shoulders", "bullish", "Intermediate",
           "Three lows with the middle one deepest. The last low is higher, so sellers are weakening.",
           ["Three lows: a deeper head between two shoulders at similar prices",
            "The neckline joins the two peaks between them", "The breakout is a close above the neckline"],
           ["A close below the right shoulder"],
           "It is easy to see one anywhere once you look for it, so stick to the breakout rule.", _HS,
           "the distance from the head to the neckline"),
    _shape("head-and-shoulders", "Head and shoulders", "bearish", "Intermediate",
           "Three peaks with the middle one highest. The last peak is lower, so buyers are weakening.",
           ["Three peaks: a higher head between two shoulders at similar prices",
            "The neckline joins the two dips between them", "The breakdown is a close below the neckline"],
           ["A close above the right shoulder"],
           "In strong markets the neckline break is often a trap and the price climbs back above it.", flip(_HS),
           "the distance from the head to the neckline"),
    _shape("ascending-triangle", "Ascending triangle", "bullish", "Intermediate",
           "The price keeps hitting the same ceiling while each dip is shallower.",
           ["Two highs at about the same price", "The lows between them are rising", "The breakout is a close above the ceiling"],
           ["A close below the last rising low"],
           "Breakouts on low volume often fall straight back into the triangle.", _TRIANGLE),
    _shape("descending-triangle", "Descending triangle", "bearish", "Intermediate",
           "The price keeps hitting the same floor while each bounce is weaker.",
           ["Two lows at about the same price", "The highs between them are falling", "The breakdown is a close below the floor"],
           ["A close above the last falling high"],
           "Good news can flip it: descending triangles do break upward.", flip(_TRIANGLE)),
    _shape("symmetrical-triangle-up", "Symmetrical triangle, upward break", "bullish", "Intermediate",
           "Swings get smaller from both sides until the price escapes upward. A small one after a sharp rise is called a pennant.",
           ["Highs are falling and lows are rising", "The breakout is a close above the line joining the highs"],
           ["A close back below the last low inside the triangle"],
           "The shape says nothing about direction in advance, and the first break is often false.", _SYMM),
    _shape("symmetrical-triangle-down", "Symmetrical triangle, downward break", "bearish", "Intermediate",
           "Swings get smaller from both sides until the price escapes downward.",
           ["Highs are falling and lows are rising", "The breakdown is a close below the line joining the lows"],
           ["A close back above the last high inside the triangle"],
           "The shape says nothing about direction in advance, and the first break is often false.", flip(_SYMM)),
    _shape("falling-wedge", "Falling wedge", "bullish", "Advanced",
           "The price is falling, but the lines above and below it are squeezing together: each push lower achieves less.",
           ["Highs and lows are both falling", "The highs fall faster, so the lines converge",
            "The breakout is a close above the line joining the highs"],
           ["A close below the last low"],
           "A steep downtrend can look like a wedge for months while it keeps falling.", _WEDGE),
    _shape("rising-wedge", "Rising wedge", "bearish", "Advanced",
           "The price is rising, but the lines above and below it are squeezing together: each push higher achieves less.",
           ["Highs and lows are both rising", "The lows rise faster, so the lines converge",
            "The breakdown is a close below the line joining the lows"],
           ["A close above the last high"],
           "In bull markets, prices can grind up inside a wedge far longer than seems reasonable.", flip(_WEDGE)),
    _shape("rectangle-breakout", "Rectangle breakout", "bullish", "Beginner",
           "The price bounces between a flat floor and a flat ceiling, then closes above the ceiling.",
           ["Two highs at about the same price", "Two lows at about the same price", "The breakout is a close above the ceiling"],
           ["A close back in the middle of the range"],
           "False breakouts are common because everyone can see the same ceiling.", _RECT),
    _shape("rectangle-breakdown", "Rectangle breakdown", "bearish", "Beginner",
           "The price bounces between a flat floor and a flat ceiling, then closes below the floor.",
           ["Two highs at about the same price", "Two lows at about the same price", "The breakdown is a close below the floor"],
           ["A close back in the middle of the range"],
           "A quick dip below the floor that recovers the next day is a common shake-out.", flip(_RECT)),
    _shape("bull-flag", "Bull flag", "bullish", "Beginner",
           "A sharp rise (the pole), a short gentle pullback (the flag), then the rise resumes.",
           ["A steep rise in ten days or less", "Five to fifteen days of rest that give back no more than half of it",
            "The breakout is a close above the top of the pole"],
           ["A close below the lowest price of the flag"],
           "If the rise came from one-off news, there may be no second leg.", _FLAG, "the height of the pole"),
    _shape("bear-flag", "Bear flag", "bearish", "Beginner",
           "A sharp fall (the pole), a short weak bounce (the flag), then the fall resumes.",
           ["A steep fall in ten days or less", "Five to fifteen days of bounce that recover no more than half of it",
            "The breakdown is a close below the bottom of the pole"],
           ["A close above the highest price of the flag"],
           "After panic selling the bounce can keep going instead of failing.", flip(_FLAG), "the height of the pole"),
    _shape("cup-and-handle", "Cup and handle", "bullish", "Advanced",
           "A long, rounded dip back to the old high, then a small pullback before a new high.",
           ["A rounded dip of 10% to 40% lasting about six weeks to six months", "The two rims are at about the same price",
            "A handle of one to four weeks that gives back at most half of the cup", "The breakout is a close above the rim"],
           ["A close below the lowest price of the handle"],
           "V-shaped dips and deep handles are not this pattern, and weak markets break it.", _CUP, "the depth of the cup"),
]


def _signal(id, name, bias, level, timeframe, summary, spot, act, wrong, fails, diagram):
    return {"id": id, "name": name, "family": "indicator", "bias": bias, "difficulty": level, "timeframe": timeframe,
            "summary": summary, "spot": spot, "act": act, "wrong": wrong, "fails": fails, "diagram": diagram}


def _two(price, other, label, base=None):
    """A price line plus the indicator it is compared with; `base` marks indicator levels on their own scale."""
    return {"type": "signal", "price": price, "other": other, "label": label, "levels": base or []}


_SELL = ["If you own the stock, consider selling part of it or raising your stop"]

INDICATORS = [
    _signal("golden-cross", "Golden cross", "bullish", "Beginner", "Months",
            "The 50-day average price climbs above the 200-day average: the medium-term trend has turned up.",
            ["The 50-day simple moving average crosses above the 200-day"],
            ["Trend followers buy at the cross and hold while the 50-day stays on top"],
            ["The 50-day crosses back below the 200-day"],
            "It is slow. Much of the rise has happened before it fires, and flat markets cross back and forth.",
            _two([60, 48, 40, 38, 42, 50, 58, 66, 74], [56, 54, 52, 50, 49, 49, 50, 52, 54], "200-day average")),
    _signal("death-cross", "Death cross", "bearish", "Beginner", "Months",
            "The 50-day average price drops below the 200-day average: the medium-term trend has turned down.",
            ["The 50-day simple moving average crosses below the 200-day"], _SELL,
            ["The 50-day crosses back above the 200-day"],
            "It often fires near the low of a short, sharp drop, just before the recovery.",
            _two([40, 52, 60, 62, 58, 50, 42, 34, 26], [44, 46, 48, 50, 51, 51, 50, 48, 46], "200-day average")),
    _signal("above-200-day", "Price crosses above the 200-day average", "bullish", "Beginner", "Weeks to months",
            "The close moves above the long-term average that many investors use as the line between good and bad markets.",
            ["Yesterday closed at or below the 200-day average, today closes above it"],
            ["Often used as a filter: only look for buys while the price is above it"], ["A close back below the average"],
            "The price can cross back and forth many times in a sideways market.",
            _two([35, 38, 34, 40, 45, 52, 58, 62, 68], [48, 48, 47, 47, 47, 47, 48, 49, 50], "200-day average")),
    _signal("below-200-day", "Price crosses below the 200-day average", "bearish", "Beginner", "Weeks to months",
            "The close moves below the long-term average, which many investors treat as a warning.",
            ["Yesterday closed at or above the 200-day average, today closes below it"], _SELL,
            ["A close back above the average"], "Short dips below the average in a healthy market are common.",
            _two([65, 62, 66, 60, 55, 48, 42, 38, 32], [52, 52, 53, 53, 53, 53, 52, 51, 50], "200-day average")),
    _signal("rsi-oversold", "RSI leaves oversold", "bullish", "Beginner", "Days to weeks",
            "RSI scores recent gains against losses from 0 to 100. Below 30 the selling has been unusually one-sided; this fires when it recovers.",
            ["RSI(14) was below 30 and closes back above it"],
            ["Look for a bounce, preferably in a stock that is still above its 200-day average"],
            ["The price closes below its recent low"],
            "In a real downtrend RSI can visit 30 again and again while the price keeps falling.",
            _two([80, 70, 58, 46, 38, 36, 42, 50, 56], [55, 45, 36, 26, 20, 24, 34, 44, 52], "RSI", [30])),
    _signal("rsi-overbought", "RSI leaves overbought", "bearish", "Beginner", "Days to weeks",
            "Above 70 the buying has been unusually one-sided; this fires when RSI falls back under it.",
            ["RSI(14) was above 70 and closes back below it"], _SELL, ["The price closes above its recent high"],
            "Strong stocks stay overbought for weeks, and selling every time means missing the best runs.",
            _two([20, 30, 42, 54, 62, 64, 58, 50, 44], [45, 55, 64, 74, 80, 76, 66, 56, 48], "RSI", [70])),
    _signal("bullish-divergence", "Bullish RSI divergence", "bullish", "Advanced", "Weeks",
            "The price makes a lower low but RSI makes a higher low: the second fall had less force.",
            ["Two swing lows, the second at a lower price", "RSI at the second low is at least 3 points higher",
             "RSI at the first low was below 40"],
            ["Wait for the price to rise above the swing high between the lows"], ["A close below the second low"],
            "Divergence can repeat several times before a downtrend ends.",
            _two([75, 55, 38, 50, 56, 44, 30, 42, 54], [55, 38, 22, 40, 48, 40, 33, 45, 56], "RSI")),
    _signal("bearish-divergence", "Bearish RSI divergence", "bearish", "Advanced", "Weeks",
            "The price makes a higher high but RSI makes a lower high: the second rise had less force.",
            ["Two swing highs, the second at a higher price", "RSI at the second high is at least 3 points lower",
             "RSI at the first high was above 60"], _SELL, ["A close above the second high"],
            "Long bull runs show bearish divergence for months without falling.",
            _two([25, 45, 62, 50, 44, 56, 70, 58, 46], [45, 62, 78, 60, 52, 60, 67, 55, 44], "RSI")),
    _signal("macd-bullish-cross", "MACD bullish cross", "bullish", "Intermediate", "Weeks",
            "MACD compares a fast and a slow average. When it crosses above its own signal line, momentum is improving.",
            ["MACD(12, 26) crosses above its 9-day signal line"], ["Use it as a timing aid inside an existing uptrend"],
            ["MACD crosses back below the signal line"],
            "It fires often, and in sideways markets roughly every couple of weeks, for no gain.",
            _two([30, 26, 26, 32, 42, 54, 62, 68, 72], [44, 40, 36, 34, 35, 40, 47, 54, 60], "Signal line")),
    _signal("macd-bearish-cross", "MACD bearish cross", "bearish", "Intermediate", "Weeks",
            "MACD crosses below its signal line: momentum is fading.",
            ["MACD(12, 26) crosses below its 9-day signal line"], _SELL, ["MACD crosses back above the signal line"],
            "In uptrends it often marks a pause, not a fall.",
            _two([70, 74, 74, 68, 58, 46, 38, 32, 28], [56, 60, 64, 66, 65, 60, 53, 46, 40], "Signal line")),
    _signal("bollinger-squeeze", "Bollinger squeeze", "neutral", "Intermediate", "Weeks",
            "Bollinger Bands widen when prices swing and narrow when they calm down. Very narrow bands often come before a bigger move.",
            ["The gap between the bands is the narrowest in six months"],
            ["Watch for a close outside either band; the squeeze gives no direction"],
            ["No trade exists until the price leaves the bands"],
            "Calm can last for weeks, and the first move out is often in the wrong direction.",
            _two([40, 62, 38, 58, 45, 53, 49, 51, 50], [70, 70, 68, 65, 60, 57, 54, 53, 53], "Upper band")),
    _signal("new-52-week-high", "New 52-week high", "bullish", "Beginner", "Weeks to months",
            "The price closes above everything in the past year. Everyone who bought in that year is in profit.",
            ["Today's close is above the highest price of the previous 252 trading days", "It is the first in at least a month"],
            ["Momentum traders buy strength here instead of waiting for a dip"], ["A close back below the old high"],
            "It feels late, and late in a bull market it is.",
            _two([40, 55, 60, 48, 42, 50, 57, 66, 74], [60, 60, 60, 60, 60, 60, 60, 60, 60], "Old high")),
    _signal("new-52-week-low", "New 52-week low", "bearish", "Beginner", "Weeks to months",
            "The price closes below everything in the past year. Everyone who bought in that year is at a loss.",
            ["Today's close is below the lowest price of the previous 252 trading days", "It is the first in at least a month"],
            [*_SELL, "Cheap can get cheaper: a new low is not a reason to buy"], ["A close back above the old low"],
            "In a market-wide panic, good companies hit new lows and recover quickly.",
            _two([60, 45, 40, 52, 58, 50, 43, 34, 26], [40, 40, 40, 40, 40, 40, 40, 40, 40], "Old low")),
    _signal("gap-up", "Gap up", "bullish", "Beginner", "Days",
            "The whole day trades above yesterday's high, leaving a hole in the chart. Usually caused by news.",
            ["Today's low is above yesterday's high", "The hole is at least half of a normal day's range"],
            ["Find out what the news was before anything else", "Some traders buy if the gap is still open days later"],
            ["The price closes back inside the gap"], "Many gaps fill, especially ones without real news behind them.",
            _candles(_UP[:3], [53, 58, 52, 57])),
    _signal("gap-down", "Gap down", "bearish", "Beginner", "Days",
            "The whole day trades below yesterday's low, leaving a hole in the chart. Usually caused by news.",
            ["Today's high is below yesterday's low", "The hole is at least half of a normal day's range"],
            ["Find out what the news was before anything else", *_SELL], ["The price closes back inside the gap"],
            "The worst of the selling is often on day one, so selling into it can be selling the low.",
            flip(_candles(_UP[:3], [53, 58, 52, 57]))),
    _signal("volume-spike", "Volume spike", "neutral", "Beginner", "Days",
            "Far more shares change hands than usual. Something changed, and large investors are acting on it.",
            ["Today's volume is at least three times its 50-day average"],
            ["Read it with the price: a big move on big volume carries more weight than one on low volume"],
            ["It is a prompt to investigate, not a trade"],
            "Index changes and options expiry days cause spikes that mean nothing about the company.",
            {"type": "bars", "values": [22, 28, 20, 25, 30, 24, 27, 92, 48]}),
]


# ---------- options ----------

SPOT, VOL, DAYS = 100, 0.30, 45


def _premium(kind, strike):
    """Black-Scholes price for the examples (stock at 100, 30% volatility, 45 days, no interest)."""
    s = VOL * math.sqrt(DAYS / 365)
    d1 = math.log(SPOT / strike) / s + s / 2
    cdf = lambda x: (1 + math.erf(x / math.sqrt(2))) / 2  # noqa: E731
    call = SPOT * cdf(d1) - strike * cdf(d1 - s)
    return round(call if kind == "call" else call - SPOT + strike, 2)


def payoff(legs, price):
    """Profit per share at expiry. Each leg is {side, kind, strike, premium, qty}."""
    total = 0.0
    for leg in legs:
        sign = 1 if leg["side"] == "buy" else -1
        worth = {"stock": price, "call": max(price - leg["strike"], 0), "put": max(leg["strike"] - price, 0)}[leg["kind"]]
        total += sign * leg["qty"] * (worth - leg["premium"])
    return round(total, 2)


def _numbers(legs):
    """Max profit, max loss (None when unlimited) and breakevens. The payoff only bends at the strikes."""
    knots = sorted({0, *(leg["strike"] for leg in legs if leg["kind"] != "stock")})
    values = [payoff(legs, k) for k in knots]
    far = knots[-1] + 100
    slope = round(payoff(legs, far) - values[-1], 2)
    points = [*zip(knots, values, strict=True), (far, values[-1] + slope)]
    evens = []
    for (x1, y1), (x2, y2) in zip(points, points[1:], strict=False):
        if y1 * y2 < 0:
            evens.append(round(x1 + (x2 - x1) * -y1 / (y2 - y1), 2))
    return {"max_profit": None if slope > 0 else max(values), "max_loss": None if slope < 0 else -min(values), "breakevens": evens}


def _option(id, name, bias, level, summary, legs, wrong, fails, act):
    built = [{"side": side, "kind": kind, "strike": strike, "qty": qty,
              "premium": SPOT if kind == "stock" else _premium(kind, strike)} for side, kind, strike, qty in legs]
    spot = ["Buy 100 shares at $100" if leg["kind"] == "stock" else
            f"{leg['side'].capitalize()} {leg['qty']} {leg['kind']}{'s' if leg['qty'] > 1 else ''} at strike ${leg['strike']} "
            f"(about ${leg['premium']:.2f} per share)" for leg in built]
    prices = list(range(70, 131))
    return {"id": id, "name": name, "family": "options", "bias": bias, "difficulty": level, "timeframe": "Until expiry",
            "summary": summary, "spot": spot, "act": act, "wrong": wrong, "fails": fails, "legs": built,
            "numbers": _numbers(built),
            "diagram": {"type": "payoff", "prices": prices, "values": [payoff(built, p) for p in prices], "spot": SPOT}}


OPTIONS = [
    _option("long-call", "Long call", "bullish", "Beginner",
            "The right to buy at a fixed price. You profit from a big rise and can lose only what you paid.",
            [("buy", "call", 100, 1)], ["Many traders sell once half the premium is gone"],
            "The stock must rise soon and by more than the premium. Slow gains still lose money.",
            ["Used when you expect a clear rise before expiry"]),
    _option("long-put", "Long put", "bearish", "Beginner",
            "The right to sell at a fixed price. You profit from a big fall and can lose only what you paid.",
            [("buy", "put", 100, 1)], ["Many traders sell once half the premium is gone"],
            "Puts get expensive exactly when everyone is worried, so the fall may already be priced in.",
            ["Used when you expect a clear fall before expiry"]),
    _option("covered-call", "Covered call", "neutral", "Beginner",
            "You own 100 shares and sell someone the right to buy them at a higher price. You collect income and give up big gains.",
            [("buy", "stock", 0, 1), ("sell", "call", 105, 1)], ["The stock falls: you still own it, and the premium covers only a little"],
            "You keep nearly all of the downside of owning the stock but only a slice of the upside.",
            ["Used on shares you'd be happy to sell at the strike price"]),
    _option("cash-secured-put", "Cash-secured put", "bullish", "Beginner",
            "You are paid to promise you'll buy 100 shares at a lower price, and keep the cash ready to do it.",
            [("sell", "put", 95, 1)], ["The stock falls far below the strike and you must still buy at the strike"],
            "A crash costs almost as much as owning the stock, for a small fixed income.",
            ["Used on a stock you want to own anyway, at a price you like"]),
    _option("protective-put", "Protective put", "bullish", "Beginner",
            "You own 100 shares and buy a put as insurance. Below the strike, your loss stops growing.",
            [("buy", "stock", 0, 1), ("buy", "put", 95, 1)], ["Nothing goes wrong: the insurance expires and its cost is gone"],
            "Buying insurance all the time slowly eats the stock's return.",
            ["Used to hold through a risky event, such as earnings"]),
    _option("collar", "Collar", "neutral", "Intermediate",
            "You own shares, buy a put for protection, and sell a call to help pay for it. Both your loss and your gain are capped.",
            [("buy", "stock", 0, 1), ("buy", "put", 95, 1), ("sell", "call", 105, 1)], ["A big rise: your shares are sold at the call strike"],
            "You give up the large gains that make owning stocks worthwhile.",
            ["Used to protect a profit you already have without paying much"]),
    _option("bull-call-spread", "Bull call spread", "bullish", "Intermediate",
            "Buy a call and sell a higher one to cut the cost. Profit and loss are both capped.",
            [("buy", "call", 100, 1), ("sell", "call", 110, 1)], ["The stock is below the lower strike at expiry"],
            "A huge rally pays no more than a modest one.", ["Used when you expect a moderate rise"]),
    _option("bear-put-spread", "Bear put spread", "bearish", "Intermediate",
            "Buy a put and sell a lower one to cut the cost. Profit and loss are both capped.",
            [("buy", "put", 100, 1), ("sell", "put", 90, 1)], ["The stock is above the higher strike at expiry"],
            "A crash pays no more than a modest fall.", ["Used when you expect a moderate fall"]),
    _option("bull-put-spread", "Bull put spread", "bullish", "Intermediate",
            "Sell a put and buy a lower one as protection. You are paid up front and keep it if the stock holds up.",
            [("sell", "put", 95, 1), ("buy", "put", 90, 1)], ["The stock drops below the strike you sold"],
            "You win often but small, and one loss can erase several wins.", ["Used when you expect the stock to stay flat or rise"]),
    _option("bear-call-spread", "Bear call spread", "bearish", "Intermediate",
            "Sell a call and buy a higher one as protection. You are paid up front and keep it if the stock stays down.",
            [("sell", "call", 105, 1), ("buy", "call", 110, 1)], ["The stock rises above the strike you sold"],
            "You win often but small, and one loss can erase several wins.", ["Used when you expect the stock to stay flat or fall"]),
    _option("long-straddle", "Long straddle", "neutral", "Intermediate",
            "Buy a call and a put at the same strike. You profit from a big move in either direction.",
            [("buy", "call", 100, 1), ("buy", "put", 100, 1)], ["The stock goes nowhere"],
            "Before earnings both options are expensive, so even a big move can lose money.",
            ["Used when you expect a big move but don't know which way"]),
    _option("long-strangle", "Long strangle", "neutral", "Intermediate",
            "A cheaper straddle: the call and the put are both further from today's price, so the move must be bigger.",
            [("buy", "put", 95, 1), ("buy", "call", 105, 1)], ["The stock stays between the strikes and you lose everything you paid"],
            "It needs a very large move, and those are rarer than they feel.", ["Used when you expect a very big move in either direction"]),
    _option("iron-condor", "Iron condor", "neutral", "Advanced",
            "Sell a put spread below the price and a call spread above it. You keep the income if the stock stays in between.",
            [("buy", "put", 85, 1), ("sell", "put", 90, 1), ("sell", "call", 110, 1), ("buy", "call", 115, 1)],
            ["The stock moves past either strike you sold"],
            "Many small wins hide the occasional loss several times their size.", ["Used when you expect a quiet, sideways stock"]),
    _option("iron-butterfly", "Iron butterfly", "neutral", "Advanced",
            "Like an iron condor, but both sold strikes sit at today's price: more income, much smaller target.",
            [("buy", "put", 90, 1), ("sell", "put", 100, 1), ("sell", "call", 100, 1), ("buy", "call", 110, 1)],
            ["The stock moves away from the middle strike"], "Landing near one exact price is unlikely, so the full profit is rare.",
            ["Used when you expect almost no movement"]),
    _option("call-butterfly", "Long call butterfly", "neutral", "Advanced",
            "Buy one low call, sell two middle calls, buy one high call. A cheap bet that the stock finishes near the middle.",
            [("buy", "call", 95, 1), ("sell", "call", 100, 2), ("buy", "call", 105, 1)], ["The stock finishes outside the outer strikes"],
            "Four contracts mean four sets of trading costs on a small position.", ["Used when you have a precise price target"]),
]

PATTERNS = [*CANDLESTICKS, *CHART_PATTERNS, *INDICATORS, *OPTIONS]


def pattern_library() -> dict:
    return {"families": FAMILIES,
            "patterns": [{**p, "risk": RISK[p["family"]], "scannable": p["family"] != "options"} for p in PATTERNS]}
