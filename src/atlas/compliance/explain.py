"""Human-readable rendering of RuleResult and BasketVerdict objects (Section 6.10)."""

from atlas.contracts.results import REASON_CODES, BasketVerdict, RuleResult


def explain_rule_result(result: RuleResult) -> str:
    """Render a one-line human-readable explanation of a RuleResult."""
    key_part = f"[{result.key}]" if result.key else ""
    desc = REASON_CODES.get(result.reason_code, result.reason_code)
    m_str = "UNKNOWN" if result.measure is None else str(result.measure)
    l_str = "NONE" if result.limit is None else str(result.limit)
    return (
        f"{result.rule_id}{key_part} {result.status.value}: "
        f"measure={m_str}, limit={l_str} {result.unit} "
        f"({result.reason_code}: {desc})"
    )


def explain_verdict(verdict: BasketVerdict) -> str:
    """Render a concise multi-component explanation for a BasketVerdict."""
    if verdict.decision == "APPROVE":
        return f"Basket {verdict.basket_id}: APPROVE (cure_mode={verdict.cure_mode})"
    failed_str = ", ".join(verdict.failed) if verdict.failed else "none"
    return (
        f"Basket {verdict.basket_id}: REJECT (cure_mode={verdict.cure_mode}, failed=[{failed_str}])"
    )
