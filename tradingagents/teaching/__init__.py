"""Teaching layer for students new to investing: predict-then-reveal and jargon explainers.

Only used when config["teaching_mode"] is True; the trading graph itself is unchanged.
"""

from .glossary import GLOSSARY, detect_terms, highlight
from .log import log_prediction, load_predictions
from .predict import Prediction, ask_prediction, compare, desk_decision

__all__ = [
    "GLOSSARY", "detect_terms", "highlight",
    "log_prediction", "load_predictions",
    "Prediction", "ask_prediction", "compare", "desk_decision",
]
