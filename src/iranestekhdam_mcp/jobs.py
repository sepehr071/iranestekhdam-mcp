"""Public vacancy filters and employer profiles for Iran Estekhdam."""

from __future__ import annotations

import re
from typing import Annotated, Literal
from urllib.parse import quote, unquote

from bs4 import BeautifulSoup
from mcp.server.mcpserver.exceptions import ToolError
from pydantic import Field

from .http import SITE, fetch
from .registry import tool

Page = Annotated[int, Field(ge=1, le=5000)]
Limit = Annotated[int, Field(ge=1, le=40)]
Offset = Annotated[int, Field(ge=0, le=5000, description="Skip this many matches in the current page or filter list.")]
Query = Annotated[str, Field(max_length=100, description="Optional Persian name or phrase.")]
JOB = re.compile(r"(?:[a-z0-9]{3,10}-)?(?:استخدام|دعوت-به-همکاری|جذب)-[\w\u200c-]{1,290}")
COMPANY = re.compile(r"[\w\u200c-]{1,150}")
ARRANGEMENTS = {"onsite": "verbal", "remote": "teleworking", "project": "project"}
_DIGITS = str.maketrans("۰۱۲۳۴۵۶۷۸۹٠١٢٣٤٥٦٧٨٩", "01234567890123456789")


def _text(value):
    return " ".join(str(value or "").translate(_DIGITS).split())


async def _doc(path, params=None):
    return BeautifulSoup(await fetch(SITE + path, params), "html.parser")


def _label(tag):
    return _text(tag.get_text(" ", strip=True)) if tag else ""


def _number(tag):
    m = re.search(r"[0-9]+", _label(tag).replace(",", "").replace("٬", ""))
    return int(m[0]) if m else None


def _rating(tag):
    value = _label(tag)
    if re.fullmatch(r"[0-5](?:\.[0-9]+)?", value) and float(value) <= 5:
        return float(value)
    return None


def _normalized(s):
    return re.sub(r"[\s\u200c-]", "", _text(s).casefold().replace("ي", "ی").replace("ك", "ک"))


async def _filters(route, query, city, offset, limit):
    doc = await _doc(route)
    groups = doc.select(".option.group")
    if not groups:
        raise ToolError("The vacancy filter options are unavailable.")
    items = []
    needle = _normalized(query)
    id_key, parent_key, plural = ("city_id", "province", "cities") if city else ("role_id", "family", "roles")
    for group in groups:
        container = group.find_next_sibling("div", class_="options-container")
        if not container:
            continue
        category = _label(group)
        for option in container.select(".single-option[data-value]"):
            code = option.get("data-value")
            name = _label(option)
            if (
                isinstance(code, str)
                and code.isdecimal()
                and (needle in _normalized(name) or needle in _normalized(category))
            ):
                items.append({id_key: int(code), "name": name, parent_key: category})
    if needle:
        items.sort(key=lambda t: (needle not in _normalized(t["name"]), _normalized(t["name"]) != needle))
    return {"total": len(items), "offset": offset, plural: items[offset : offset + limit]}


@tool("Find job role IDs")
async def ie_roles(query: Query = "", offset: Offset = 0, limit: Limit = 20) -> dict:
    """Find roles by Persian name or job family for use in ie_search."""
    return await _filters("/get/jobs-children", query, False, offset, limit)


@tool("Find job locations")
async def ie_cities(query: Query = "", offset: Offset = 0, limit: Limit = 20) -> dict:
    """Find city IDs by city or province name."""
    return await _filters("/get/provinces-cities", query, True, offset, limit)


def _path(link, prefix, pattern):
    href = link.get("href") if link else None
    if not isinstance(href, str):
        return None
    path = unquote(href.removeprefix(SITE))
    if path.startswith(prefix) and pattern.fullmatch(path[len(prefix) :]):
        return path[len(prefix) :]
    return None


def _paging(doc, page):
    numbers = [n for t in doc.select(".pagination .page-item") if (n := _number(t))]
    current = _number(doc.select_one(".pagination .active"))
    if current != page and (current is not None or page > 1):
        raise ToolError("Iran Estekhdam did not return the requested page.")
    return {"page": page, "pages": max(numbers) if numbers else page}


def _jobs(doc):
    for card in doc.select(".search-post-item"):
        title = card.select_one(".detail.title")
        job = _path(title.find_parent("a") if title else None, "/", JOB)
        if not job:
            continue
        values = [_label(x) for x in card.select("span.detail")]
        employer, location, terms = (values + ["", "", ""])[:3]
        yield {
            "job": job,
            "url": SITE + "/" + quote(job),
            "title": _label(title),
            "employer": employer,
            "location": location,
            "terms": terms,
            "age": _label(card.select_one(".date")),
        }


@tool("Search public vacancies")
async def ie_search(
    role_id: Annotated[int | None, Field(ge=1, le=9999999, description="Job role ID from ie_roles.")] = None,
    city_id: Annotated[int | None, Field(ge=1, le=9999999, description="City ID from ie_cities.")] = None,
    arrangement: Literal["all", "onsite", "remote", "project"] = "all",
    today: Annotated[
        bool, Field(description="Use the site's today filter instead of recently updated listings.")
    ] = False,
    page: Page = 1,
    offset: Offset = 0,
    limit: Limit = 10,
) -> dict:
    """Find vacancies by role, city and work arrangement in the site's result order."""
    params = {
        "job": role_id,
        "province": city_id,
        "contract": ARRANGEMENTS.get(arrangement),
        "sort": "new" if today else None,
        "page": page if page > 1 else None,
    }
    doc = await _doc("/search", params)
    if not doc.select_one(".search-holder .search-sidebar"):
        raise ToolError("Iran Estekhdam did not return a job listing.")
    total = _number(doc.select_one(".search-holder .count"))
    jobs = list(_jobs(doc))
    if not jobs and total != 0 and not doc.select_one(".search-sidebar .alert"):
        raise ToolError("Iran Estekhdam returned no readable job cards.")
    return {
        "title": _label(doc.select_one("h1")),
        "total": total,
        **_paging(doc, page),
        "on_page": len(jobs),
        "offset": offset,
        "jobs": jobs[offset : offset + limit],
    }


@tool("Get a public vacancy")
async def ie_job(
    job: Annotated[str, Field(max_length=310, description="Relative job slug from ie_search or ie_company.")],
) -> dict:
    """Read listed employment terms and the employer link for a vacancy."""
    if not JOB.fullmatch(job):
        raise ToolError("Use a job value from ie_search or ie_company.")
    doc = await _doc("/" + quote(job))
    header = doc.select_one("article .contacts-top")
    if not header or not header.select_one("h1"):
        raise ToolError("This vacancy is no longer available or the page has changed.")
    details = {
        "job": job,
        "title": _label(header.select_one("h1")),
        "url": SITE + "/" + quote(job),
        "employer": _label(header.select_one(".company-title")),
        "company": _path(header.select_one(".company-title a"), "/company/", COMPANY),
        "location": _label(header.select_one(".state")),
        "age": _label(header.select_one(".date")),
    }
    fields = {
        "fa-home": "arrangement",
        "fa-graduation-cap": "education",
        "fa-briefcase": "experience",
        "fa-credit-card": "salary",
        "fa-clock": "schedule",
    }
    for row in doc.select("article .contacts-bottom .contacts-item"):
        for icon, name in fields.items():
            if row.select_one("." + icon):
                details[name] = _label(row)[:400]
    return details


@tool("Look up employers")
async def ie_companies(query: Query = "", page: Page = 1, offset: Offset = 0, limit: Limit = 10) -> dict:
    """Find employers by name with location, size and displayed vacancy count."""
    doc = await _doc("/companies", {"search": query.strip() or None, "page": page if page > 1 else None})
    if "شرکت" not in _label(doc.select_one("h1")):
        raise ToolError("Iran Estekhdam did not return the employer directory.")
    items = []
    for link in doc.select("a[href*='/company/']"):
        company = _path(link, "/company/", COMPANY)
        names = [_label(x) for x in link.select(".details .title span")]
        if not company or not names:
            continue
        facts = [_label(x) for x in link.select(".details li:not(.green)")]
        items.append(
            {
                "company": company,
                "url": SITE + "/company/" + quote(company),
                "name": names[0],
                "english": names[1] if len(names) > 1 else None,
                "employees": next((x for x in facts if "نفر" in x), None),
                "location": next((x for x in facts if "استان" in x), None),
                "active_jobs": _number(link.select_one(".green")),
                "rating": _rating(link.select_one(".company-rate")),
            }
        )
    return {**_paging(doc, page), "offset": offset, "on_page": len(items), "companies": items[offset : offset + limit]}


@tool("Read an employer profile")
async def ie_company(
    company: Annotated[str, Field(max_length=150, description="Company slug from ie_companies or ie_job.")],
    offset: Offset = 0,
    limit: Limit = 10,
) -> dict:
    """Get employer details, sector and vacancy links published on the company profile."""
    if not COMPANY.fullmatch(company):
        raise ToolError("Use a company slug from ie_companies or ie_job.")
    path = "/company/" + quote(company)
    doc = await _doc(path)
    name = _label(doc.select_one(".fa-title"))
    if not name:
        raise ToolError("This company profile is unavailable.")
    jobs = []
    for box in doc.select(".similar-job-box"):
        job = _path(box.find_parent("a"), "/", JOB)
        if job:
            jobs.append(
                {
                    "job": job,
                    "title": _label(box.select_one("strong.ellipsis")),
                    "url": SITE + "/" + quote(job),
                    "location": _label(box.select_one(".ellipsis-badge")),
                    "age": _label(box.select_one(".footer p")),
                }
            )
    return {
        "name": name,
        "company": company,
        "url": SITE + path,
        "english": _label(doc.select_one(".en-title")),
        "employees": _label(doc.select_one(".employee-count")),
        "location": _label(doc.select_one(".inside .state")),
        "sector": _label(doc.select_one(".activity")).removeprefix("دسته:").strip(),
        "rating": _rating(doc.select_one(".company-rate")),
        "listed_jobs": len(jobs),
        "offset": offset,
        "jobs": jobs[offset : offset + limit],
    }
