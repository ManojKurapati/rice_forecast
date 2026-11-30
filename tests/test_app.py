"""End-to-end check of the dashboard with Streamlit's headless test runner.
Uses the bundled data in data/rice.sqlite."""
import warnings
from pathlib import Path

import pytest
from streamlit.testing.v1 import AppTest

warnings.filterwarnings("ignore")
APP = str(Path(__file__).resolve().parent.parent / "app.py")


def no_errors(at):
    assert not at.exception, [e.value for e in at.exception]
    assert not at.error, [e.value for e in at.error]


@pytest.fixture(scope="module")
def at():
    a = AppTest.from_file(APP, default_timeout=600).run()
    no_errors(a)
    return a


def test_loads_with_headline_figures(at):
    labels = [m.label for m in at.metric]
    assert any(l.startswith("India → Benin") for l in labels)
    assert len(at.tabs) == 8


def test_basmati_is_gone(at):
    assert "Basmati" not in at.sidebar.multiselect[0].options


def test_filters_change_the_page(at):
    at.sidebar.selectbox[0].set_value("TOGO")
    at.sidebar.multiselect[0].set_value(["Parboiled (non-basmati)", "Broken rice"])
    at.run()
    no_errors(at)
    assert any("Togo" in m.label for m in at.metric)
    at.sidebar.selectbox[0].set_value("BENIN")
    at.sidebar.number_input[0].set_value(1000)
    at.sidebar.radio[0].set_value("10th–90th percentile (ignore outliers)")
    at.run()
    no_errors(at)


def test_scenario_adjustment_changes_total(at):
    slider = next(s for s in at.slider if s.label.startswith("Adjust"))
    slider.set_value(-10)
    at.run()
    no_errors(at)
    yours = next(m for m in at.metric if m.label == "Your scenario")
    assert yours.delta and yours.delta.startswith("-10")


def test_explorer_fob_max(at):
    next(s for s in at.selectbox if s.key == "x_meas").set_value("FOB max (US$/t)")
    at.run()
    no_errors(at)
