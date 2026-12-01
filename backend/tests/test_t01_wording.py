"""T01 must state the CPT rule as ineligibility, not as something the student is required to have done."""

from app.opt.content import get_content


def test_t01_cpt_step_is_an_ineligibility_rule():
    step = get_content().tasks["T01"].steps[1].lower()
    assert "12 months or more of full-time cpt" in step
    assert "ineligible" in step
    assert "under 12 months" not in step
