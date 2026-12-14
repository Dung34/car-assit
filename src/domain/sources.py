"""Official source policy shared by collectors, preparation and structured-data import."""

from urllib.parse import urlparse, urlsplit


def is_vinfast_url(uri: str) -> bool:
    url = urlsplit(uri)
    if url.scheme != "https" or not url.hostname or url.username or url.password:
        return False
    host = url.hostname.lower()
    return (
        host == "vinfastauto.com"
        or host.endswith(".vinfastauto.com")
        or (host == "storage.googleapis.com" and url.path.startswith("/vinfast-data-01/"))
    )


def official_uri(uri: str, *, government: bool = False) -> bool:
    parsed = urlparse(uri)
    host = (parsed.hostname or "").casefold()
    if parsed.scheme != "https" or parsed.username or parsed.password:
        return False
    if government:
        # Văn bản trung ương nằm trên cổng Chính phủ (*.chinhphu.vn), không phải .gov.vn.
        return host.endswith(".gov.vn") or host == "chinhphu.vn" or host.endswith(".chinhphu.vn")
    # vinfastvn.vn (đại lý) được team chấp nhận như nguồn chính thức cho giá và thông số
    return is_vinfast_url(uri) or host == "vinfastvn.vn"
