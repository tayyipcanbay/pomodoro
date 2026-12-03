"""Page numbers for long lists (?page=2), keeping the other filters in the links."""

from math import ceil

from flask import request, url_for


def paginate(total: int, per: int) -> dict:
    try:
        page = int(request.args.get("page", 1))
    except ValueError:
        page = 1
    pages = max(1, ceil(total / per))
    page = min(max(page, 1), pages)

    def link(n: int) -> str:
        args = {k: v for k, v in request.args.items() if k != "page" and v}
        if n > 1:
            args["page"] = n
        return url_for(request.endpoint, **(request.view_args or {}), **args)

    return {"page": page, "pages": pages, "total": total, "per": per, "offset": (page - 1) * per,
            "prev": link(page - 1) if page > 1 else None, "next": link(page + 1) if page < pages else None}


def tab_link(key: str, value: str | None, keep: tuple[str, ...] = (), anchor: str | None = None) -> str:
    """The current page with one query value changed (and the page number reset).
    anchor: jump back to the tabs after the reload, for tabs that sit lower on the page."""
    args = {k: v for k, v in request.args.items() if k in keep and v}
    if value:
        args[key] = value
    else:
        args.pop(key, None)
    return url_for(request.endpoint, **(request.view_args or {}), **args) + (f"#{anchor}" if anchor else "")
