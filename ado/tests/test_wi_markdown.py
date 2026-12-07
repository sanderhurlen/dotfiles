# wi's markdown → the HTML ADO stores in descriptions and comments.

from ado import load

wi = load("wi")
md = wi.body_html


def test_html_is_kept_as_it_is():
    assert md("<p>hei <b>du</b></p>") == "<p>hei <b>du</b></p>"


def test_paragraphs_and_line_breaks():
    assert md("en\nto\n\ntre") == "<p>en<br>to</p><p>tre</p>"


def test_headings_start_at_h2():
    assert md("# Mål\n### Detalj") == "<h2>Mål</h2><h4>Detalj</h4>"
    assert md("###### dypt") == "<h6>dypt</h6>"


def test_lists_and_continuation_lines():
    assert md("- a\n  fortsatt\n* b") == "<ul><li>a fortsatt</li><li>b</li></ul>"
    assert md("1. en\n2) to") == "<ol><li>en</li><li>to</li></ol>"
    assert md("- a\n1. en") == "<ul><li>a</li></ul><ol><li>en</li></ol>"
    assert md("tekst\n- a") == "<p>tekst</p><ul><li>a</li></ul>"


def test_rule():
    assert md("a\n---\nb") == "<p>a</p><hr><p>b</p>"


def test_inline():
    assert md("**fet** og *kursiv*") == "<p><b>fet</b> og <i>kursiv</i></p>"
    assert md("[ADO](https://dev.azure.com/x?a=1&b=2)") == '<p><a href="https://dev.azure.com/x?a=1&amp;b=2">ADO</a></p>'
    assert md("2 * 3 * 4") == "<p>2 * 3 * 4</p>"  # spaced stars are not italics
    assert md("snake_case*ikke*") == "<p>snake_case*ikke*</p>"


def test_code_is_escaped_and_not_formatted():
    assert md("`a < b **x**`") == "<p><code>a &lt; b **x**</code></p>"
    assert md("1 < 2 & 3") == "<p>1 &lt; 2 &amp; 3</p>"
