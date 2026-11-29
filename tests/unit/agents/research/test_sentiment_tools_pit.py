"""Stage 32 Task 6: the sentiment tools are point in time. The dirty lake adds an article of AAA
and of BBB, a crash bar on the as-of day and a post, all known only after the cutoff: nothing of
it may show, and no item may be timed after the decision cutoff."""

from datetime import date

import pytest
from sentiment_world import AS_OF, BENCHMARK, MEMBERS, SOCIAL_CONFIG, STOCK, SentimentWorld

from atlas.agents.tools import sentiment_tools as st
from atlas.data.view import DataView


@pytest.mark.parametrize("symbol", [*MEMBERS, BENCHMARK])
def test_rows_known_later_never_show(sworld: SentimentWorld, symbol: str) -> None:
    clean = st.prefetch(sworld.view("clean", config=SOCIAL_CONFIG), symbol)
    dirty = st.prefetch(sworld.view("dirty", config=SOCIAL_CONFIG), symbol)
    assert dirty == clean
    assert st.baseline(sworld.view("dirty"), symbol) == st.baseline(sworld.view("clean"), symbol)


def test_no_item_is_timed_after_the_cutoff(sworld: SentimentWorld) -> None:
    view = sworld.view("dirty", config=SOCIAL_CONFIG)
    for symbol in (*MEMBERS, BENCHMARK):
        for item in st.prefetch(view, symbol):
            assert item.as_of < view.as_of.cutoff, item.id


def test_a_later_view_sees_the_later_rows(sworld: SentimentWorld) -> None:
    """The dirty rows are real: a view after them reads them (the tests above are not empty)."""
    later = DataView(sworld.dirty, date(2024, 6, 4), SOCIAL_CONFIG, lexicon=sworld.lexicon)
    items = st.prefetch(later, STOCK)
    found = {e.id for e in items}
    assert "news:alpaca-a900" in found and "social:st-9" in found
    assert "returns to the last bar, 2024-06-03" in items[3].text
    assert st.baseline(later, STOCK) != st.baseline(sworld.view(), STOCK)
    assert later.day > AS_OF
