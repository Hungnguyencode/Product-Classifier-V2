"""RC.27 ships Policy C (v2-rc27-qa-refined-3) byte for byte, as measured on the 11,965-row experiment."""

from product_classifier.policy_v2 import POLICY_VERSION, PROMPT_SHA256, parse_assessment


def test_policy_c_is_the_verified_prompt():
    assert POLICY_VERSION == "v2-rc27-qa-refined-3"
    assert PROMPT_SHA256 == "5c304bc3f1b97572aff76aaf31d5ee4799cee6e08570a7470d0ed9e2582af0d8"


def test_failed_output_is_never_turned_into_a_business_label():
    for raw in ("", "FIX", '{"classification":"UNSURE","confidence":0.5,"needs_review":false,"evidence":[]}'):
        assert parse_assessment(raw) is None
