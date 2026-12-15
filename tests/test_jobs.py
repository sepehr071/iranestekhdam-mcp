import pytest
from conftest import fixture

pytestmark = pytest.mark.anyio


JOB = "استخدام-حسابدار-در-نمونه"


async def test_group_matching(client, site):
    site["/get/provinces-cities"] = fixture("cities.html")
    site["/get/jobs-children"] = fixture("roles.html")
    cities = (await client.call_tool("ie_cities", {"query": "تهران"})).structured_content
    assert cities["cities"][0] == {"city_id": 90550, "name": "شهر تهران", "province": "استان تهران"}
    assert cities["total"] == 2
    roles = (await client.call_tool("ie_roles", {"query": "حسابدار", "limit": 1})).structured_content
    assert roles["total"] == 2 and roles["roles"][0]["role_id"] == 4534
    other = (await client.call_tool("ie_roles", {"query": "مالي", "offset": 1})).structured_content
    assert other["roles"][0]["role_id"] == 78828


async def test_job_listing_and_query(client, site):
    site["/search"] = fixture("search.html")
    args = {"city_id": 90550, "role_id": 4534, "arrangement": "remote", "today": True}
    result = (await client.call_tool("ie_search", args)).structured_content
    assert dict(site.calls[0].url.params) == {
        "job": "4534",
        "province": "90550",
        "contract": "teleworking",
        "sort": "new",
    }
    assert (result["page"], result["pages"], result["total"]) == (1, 4, 120)
    assert len(result["jobs"]) == 1
    job = result["jobs"][0]
    assert job["job"] == JOB and job["employer"] == "شرکت نمونه" and job["age"] == "10 ساعت پیش"
    assert job["location"] == "تهران (منطقه 3)" and "حقوق توافقی" in job["terms"]


async def test_unexpected_visible_page_number(client, site):
    site["/search"] = fixture("search.html")
    assert (await client.call_tool("ie_search", {"page": 2})).is_error


@pytest.mark.parametrize("tool,path", [("ie_companies", "companies"), ("ie_search", "search")])
async def test_no_active_page_cannot_confirm_later_results(client, site, tool, path):
    site["/" + path] = fixture(path + ".html").replace("link active", "link")
    assert (await client.call_tool(tool, {"page": 2})).is_error


async def test_employer_second_page_with_active_marker(client, site):
    site["/companies"] = fixture("companies.html") + (
        '<ul class="pagination"><li class="page-item active">۲</li><li class="page-item">۵</li></ul>'
    )
    result = (await client.call_tool("ie_companies", {"page": 2})).structured_content
    assert (result["page"], result["pages"]) == (2, 5)


async def test_job_profile(client, site):
    site["/" + JOB] = fixture("vacancy.html")
    data = (await client.call_tool("ie_job", {"job": JOB})).structured_content
    assert data["salary"] == "حقوق توافقی" and data["experience"] == "سابقه دارد (1 سال)"
    assert data["company"] == "sample" and data["schedule"] == "تمام وقت"
    assert data["education"] == "لیسانس" and data["arrangement"] == "حضوری"


async def test_companies_and_company_jobs(client, site):
    site["/companies"] = fixture("companies.html")
    site["/company/sample"] = fixture("company.html")
    found = (await client.call_tool("ie_companies", {"query": "نمونه"})).structured_content["companies"]
    assert found[0]["company"] == "sample" and found[0]["active_jobs"] == 3
    assert site.calls[0].url.params["search"] == "نمونه"
    data = (await client.call_tool("ie_company", {"company": "sample"})).structured_content
    assert data["name"] == "نمونه" and data["english"] == "Sample" and data["rating"] == 5
    assert data["jobs"][0]["job"] == JOB and data["employees"] == "51 تا 200 نفر"


async def test_no_results_vs_markup_change(client, site):
    site["/search"] = '<div class="search-holder"><span class="count">۰</span><div class="search-sidebar"></div></div>'
    result = (await client.call_tool("ie_search", {})).structured_content
    assert result["total"] == 0 and result["jobs"] == []
    site["/search"] = "<html>temporary error</html>"
    assert (await client.call_tool("ie_search", {"page": 2})).is_error


@pytest.mark.parametrize(
    "tool,args",
    [
        ("ie_search", {"city_id": 0}),
        ("ie_search", {"arrangement": "other"}),
        ("ie_job", {"job": "../استخدام-نامعتبر"}),
        ("ie_job", {"job": "حساب-کاربری"}),
        ("ie_company", {"company": "../private"}),
        ("ie_companies", {"page": 0}),
        ("ie_roles", {"limit": 0}),
    ],
)
async def test_invalid_args(client, site, tool, args):
    assert (await client.call_tool(tool, args)).is_error
    assert not site.calls
