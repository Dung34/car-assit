"""Survey model/year manuals and select PDF or latest-year HTML sources."""

from . import api
from .storage import document_id, now


def discover(previous: dict, limiter: api.RateLimiter) -> dict:
    response = api.request_json(f"{api.API_ROOT}/carModel?lang=vi&country=vn", limiter)
    data = response.get("data")
    groups = data.get("models") if isinstance(data, dict) else None
    if not isinstance(groups, dict):
        raise ValueError("carModel response has no model groups")
    old = {(item["model_name"], str(item["year"])): item for item in previous.get("manuals", [])}
    manuals = []
    for category, models in groups.items():
        if not isinstance(models, list):
            raise ValueError("Invalid model group")
        for model in models:
            if (
                not isinstance(model, dict)
                or not isinstance(model.get("versions"), list)
                or not isinstance(model.get("model_name"), str)
                or not isinstance(model.get("model_code"), str)
            ):
                raise ValueError("Invalid carModel entry")
            for year in model["versions"]:
                model_name, year = model["model_name"], str(year)
                item = {
                    "model_name": model_name,
                    "model_code": str(model["model_code"]),
                    "category": category,
                    "year": year,
                    "menu_api_url": api.menu_url(model_name, year),
                }
                prior = old.get((model_name, year))
                try:
                    menu = api.request_json(item["menu_api_url"], limiter)
                    downloads = menu.get("downloads") or []
                    if not isinstance(downloads, list):
                        raise ValueError("Invalid PDF downloads list")
                    links = [entry.get("href") for entry in downloads if isinstance(entry, dict)]
                    candidates = [
                        uri for uri in [menu.get("pdf"), *links] if api.is_manual_pdf(uri)
                    ]
                    item["pdf_url"] = candidates[0] if candidates else None
                    item["other_pdf_urls"] = list(dict.fromkeys(candidates[1:]))
                    item["status"] = (
                        "pdf" if candidates else "html_only" if menu.get("data") else "no_content"
                    )
                    if prior and prior.get("pdf_url") == item["pdf_url"]:
                        for field in (
                            "checksum_sha256",
                            "retrieved_at",
                            "bytes",
                            "local_path",
                            "collection",
                            "doc_id",
                        ):
                            if field in prior:
                                item[field] = prior[field]
                    item.setdefault("doc_id", document_id(item))
                except ValueError as exc:
                    item.update(status="error", error=str(exc))
                    if prior and prior.get("collection"):
                        item["collection"] = prior["collection"]
                manuals.append(item)
    return previous | {
        "source_page": "https://om.vinfastauto.com/vi_vn/",
        "surveyed_at": now(),
        "manuals": manuals,
    }


def select(survey: dict, kind: str = "all", models: list[str] | None = None) -> list[dict]:
    entries = survey["manuals"]
    if models:
        unknown = set(models) - {item["model_name"] for item in entries}
        if unknown:
            raise ValueError(f"Unknown manual model_name: {', '.join(sorted(unknown))}")
        entries = [item for item in entries if item["model_name"] in models]
    latest = {}
    for item in entries:
        name = item["model_name"]
        if name not in latest or int(item["year"]) > int(latest[name]["year"]):
            latest[name] = item
    return [
        item
        for item in entries
        if (kind in {"all", "pdf"} and item["status"] == "pdf")
        or (
            kind in {"all", "html"}
            and item["status"] == "html_only"
            and latest[item["model_name"]] is item
        )
    ]
