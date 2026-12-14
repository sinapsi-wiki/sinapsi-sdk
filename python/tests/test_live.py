"""Live tests. The first group makes a few read-only, unauthenticated calls to public wikis.
The second group needs SINAPSI_TOKEN and SINAPSI_TEST_SPACE (a throwaway space with fake data)."""
import os
import uuid

import pytest

from sinapsi import ConflictError, Sinapsi

pytestmark = pytest.mark.live
RUN_LIVE = os.environ.get("SINAPSI_LIVE", "1") != "0"


@pytest.mark.skipif(not RUN_LIVE, reason="SINAPSI_LIVE=0")
def test_public_catalogue_and_search():
    with Sinapsi(token="") as c:
        wikis = c.list_public_wikis()
        assert any(w.id == "geo" for w in wikis)
        hits = c.search_public("geo", "citations")
        assert hits and hits[0].slug


@pytest.mark.skipif(not RUN_LIVE, reason="SINAPSI_LIVE=0")
def test_public_page_and_missing_page():
    from sinapsi import PageNotFoundError
    with Sinapsi(token="") as c:
        page = c.get_public_page("geo", "overview")
        assert page.body
        with pytest.raises(PageNotFoundError):
            c.get_public_page("geo", "no-such-page-zzz")


needs_account = pytest.mark.skipif(
    not (os.environ.get("SINAPSI_TOKEN") and os.environ.get("SINAPSI_TEST_SPACE")),
    reason="set SINAPSI_TOKEN and SINAPSI_TEST_SPACE (a throwaway space with fake data) to run",
)


@needs_account
def test_two_agents_conflict_and_update_page():
    space = os.environ["SINAPSI_TEST_SPACE"]
    slug = "sdk-test/" + uuid.uuid4().hex[:8]
    a = Sinapsi(space=space, agent="sdk-test-a")
    b = Sinapsi(space=space, agent="sdk-test-b")
    first = a.write_page(slug, "SDK test page", "## Limit\n\nThe limit is 50 MB.")
    seen_by_b = b.get_page(slug)
    a.update_page(slug, lambda t: t.replace("50", "25"))
    with pytest.raises(ConflictError) as info:
        b.write_page(slug, "SDK test page", "## Limit\n\nThe limit is 75 MB.", base_version=seen_by_b.version)
    assert info.value.current_version
    assert info.value.changed_sections_now_say
    result = b.update_page(slug, lambda t: t.replace("25", "30"))
    assert result.version != first.version
    assert "30 MB" in b.get_page(slug).body
