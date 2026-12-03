"""Notes as a student writes them: maths, a folded solution, the Write/Preview tabs, saving."""

from tests.e2e.conftest import sign_in

BODY = r"""## Rotations

A rotation by $\theta$ has eigenvalues $\cos\theta \pm i \sin\theta$ and $\det(R_\theta) = 1$.

$$\lim_{n\to\infty} \left(1 + \frac{x}{n}\right)^n = \exp x$$

::: solution Exercise 1
Use $\cos^2\theta + \sin^2\theta = 1$.
:::
"""


def test_write_preview_save_and_read_a_note(page):
    page.set_viewport_size({"width": 700, "height": 900})        # narrow: where the tabs used to drop below Save
    sign_in(page)
    page.goto("/notes/new")
    page.fill("input[name=title]", "Rotations")
    page.fill("#body", BODY)

    tabs, editor, save = (page.locator(s).bounding_box() for s in (".editor-tabs", "#body", ".actions button[type=submit]"))
    assert tabs["y"] < editor["y"] < save["y"]                    # Write/Preview sit above the editor

    page.click("#tab-preview")
    page.wait_for_selector("#preview math")
    html = page.inner_html("#preview")
    assert "<mo>±</mo>" in html and 'width="0.1667em"' in html   # operator and function spacing as in TeX
    assert "<munder>" in html                                     # the limit sits under "lim" in display maths

    page.click("#tab-write")
    page.click(".actions button[type=submit]")
    page.wait_for_url("**/notes/*")
    assert page.locator("h1").text_content().strip() == "Rotations"
    summary = page.locator("details.callout.solution summary")
    assert summary.text_content().strip() == "Solution: Exercise 1"
    assert not page.locator("details.callout.solution").evaluate("d => d.open")      # folded until opened
    summary.click()
    assert page.locator("details.callout.solution").evaluate("d => d.open")


def test_add_topics_one_after_another(page):
    sign_in(page)
    page.goto("/edit/course/new")
    page.fill("input[name=name]", "Linear Algebra")
    page.select_option("select[name=status]", "active")
    page.click(".actions button.btn:not(.btn-quiet)")
    page.wait_for_load_state()
    page.goto("/study")
    page.click("text=Linear Algebra")
    page.wait_for_url("**/study/courses/*")
    page.click("a[href^='/edit/topic/new']")
    for name in ("Eigenvalues", "Gaussian elimination"):
        page.fill("input[name=name]", name)
        page.click("button[name=again]")
        page.wait_for_selector(f"text=Added “{name}”")
    page.fill("input[name=name]", "SVD")
    page.click(".actions button.btn:not(.btn-quiet)")
    page.wait_for_url("**/study/courses/*")
    text = page.text_content("main")
    assert all(t in text for t in ("Eigenvalues", "Gaussian elimination", "SVD")) and "3 topics" in text
