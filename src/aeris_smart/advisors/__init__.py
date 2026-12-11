"""Advisors propose a choice from a fixed list of options.

An advisor never acts. Its answer must be one of the options it was given and
carry a confidence; the caller decides whether to use it (AERIS-P1, Governed
Augmentation). Any advisor error means "no advice", and the caller falls back
to deterministic rules (AERIS-P4, SMART-P4).
"""

from .base import Advice, AdvisorError, Advisor, RuleAdvisor, FailingAdvisor, ScriptedAdvisor

__all__ = ["Advice", "AdvisorError", "Advisor", "RuleAdvisor", "FailingAdvisor", "ScriptedAdvisor"]
