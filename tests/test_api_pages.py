"""The generated pages of docs/pydoc describe the package as it is, and nothing of the machine they were made on.

``python builddocs.py`` in docs/pydoc makes them again.
"""
import inspect
import pathlib
import re

import pytest

from pydispatch import dispatcher, errors, robust, robustapply, saferef

PAGES = pathlib.Path(__file__).parent.parent / "docs" / "pydoc"


@pytest.mark.parametrize("module", [dispatcher, errors, robust, robustapply, saferef], ids=lambda module: module.__name__)
def test_a_page_has_every_public_function_and_class_and_its_parameters(module):
    page = (PAGES / (module.__name__ + ".html")).read_text()
    for name, value in vars(module).items():
        if name.startswith("_") or getattr(value, "__module__", None) != module.__name__:
            continue
        if inspect.isfunction(value):
            assert 'name="-%s"' % name in page
            entry = page.split('name="-%s"' % name)[1].split("</dt>")[0]
            assert [each for each in inspect.signature(value).parameters if each not in entry] == []
        elif inspect.isclass(value):
            assert 'name="%s"' % name in page


@pytest.mark.parametrize("path", sorted(PAGES.glob("pydispatch*.html")), ids=lambda path: path.stem)
def test_a_page_names_no_version_or_file(path):
    page = path.read_text()
    for unwanted in ("(version", "__version__", "__file__", "file:/", "/home/", " at 0x"):
        assert unwanted not in page


@pytest.mark.parametrize("path", sorted(PAGES.glob("pydispatch*.html")), ids=lambda path: path.stem)
def test_a_page_links_to_pages_that_exist(path):
    linked = set(re.findall(r'href="([^"#]+\.html)', path.read_text()))
    assert [each for each in sorted(linked) if not (PAGES / each).exists()] == []
