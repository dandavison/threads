import pytest

from threads import backend
from threads.notion.backend import NotionBackend

PAGE_ID = "4138fc5677388094b495e58760a3112c"


@pytest.mark.parametrize(
    "url",
    [
        f"https://www.notion.so/temporalio/Draft-{PAGE_ID}",
        f"https://notion.so/{PAGE_ID}",
        f"https://app.notion.com/p/temporalio/Draft-ACT-Planning-2027-{PAGE_ID}",
        f"https://www.notion.com/temporalio/Draft-{PAGE_ID}?pvs=4",
    ],
)
def test_a_notion_page_url_on_either_of_notions_domains_is_a_notion_page(
    url: str,
) -> None:
    b = backend.for_url(url)
    assert isinstance(b, NotionBackend)
    assert b.page_key(url) == b.page_key(f"https://www.notion.so/{PAGE_ID}")
