import pytest

pytestmark = [pytest.mark.live, pytest.mark.anyio]


async def test_live_jobs(client):
    places = (await client.call_tool("ie_cities", {"query": "تهران"})).structured_content
    city = next(x for x in places["cities"] if x["name"] == "شهر تهران")
    jobs = (await client.call_tool("ie_roles", {"query": "حسابدار"})).structured_content
    role = next(x for x in jobs["roles"] if x["name"] == "حسابدار")
    data = (
        await client.call_tool("ie_search", {"city_id": city["city_id"], "role_id": role["role_id"]})
    ).structured_content
    assert data["jobs"] and data["total"] > 0
    if data["pages"] > 1:
        second = (
            await client.call_tool("ie_search", {"city_id": city["city_id"], "role_id": role["role_id"], "page": 2})
        ).structured_content
        assert second["page"] == 2 and second["jobs"] and second["jobs"] != data["jobs"]
    card = data["jobs"][0]
    detail = (await client.call_tool("ie_job", {"job": card["job"]})).structured_content
    assert detail["title"] and detail["url"] == card["url"]
    remote = (await client.call_tool("ie_search", {"arrangement": "remote"})).structured_content
    assert remote["jobs"]


async def test_live_employers(client):
    employers = (await client.call_tool("ie_companies", {"query": "دیجی"})).structured_content
    card = next(x for x in employers["companies"] if x["company"] == "digikala")
    info = (await client.call_tool("ie_company", {"company": card["company"]})).structured_content
    assert info["name"] == card["name"] and info["employees"] and isinstance(info["jobs"], list)
