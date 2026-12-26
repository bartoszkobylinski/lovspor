"""Deterministic rendering of the superscript forms introduced by renderer 10."""

from lovspor.rendering.markdown_renderer import render_markdown


def test_superscripts_and_notes_render_identically_on_repeated_calls() -> None:
    source = b"""<html><body><main><p>1 x 10<sup>-6</sup> Bq;
    grense 20<sup>2</sup></p><p>NaNO3<sub>3</sub></p></main></body></html>"""

    first = render_markdown(source).encode("utf-8")
    second = render_markdown(source).encode("utf-8")

    assert first == second
    assert b"10^-6" in first
    assert b"20[^2]" in first
    assert b"NaNO3_3" in first
