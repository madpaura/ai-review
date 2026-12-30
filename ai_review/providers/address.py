"""From a clone URL to the host, the repository and the API address, and back."""
from __future__ import annotations

import re
from dataclasses import dataclass
from urllib.parse import unquote, urlsplit

NAME = re.compile(r"~?[\w.-]+")


@dataclass
class Address:
    provider: str
    repo: str
    api_url: str = ""


def read(url: str) -> Address:
    """Also takes the address of the repository's page, since that is what people have open. Raises ValueError with advice."""
    url = url.strip()
    if m := re.fullmatch(r"(?:ssh://)?(?:[^@/\s]+@)?(github\.com|bitbucket\.org)[:/](?!/)(.+)", url):
        url = f"https://{m[1]}/{m[2]}"  # the same repository over HTTPS
    elif re.match(r"ssh://|git://|[^@/\s]+@[^:/\s]+:", url):
        raise ValueError("Use the HTTPS clone URL. The token signs in over HTTPS, not over SSH.")
    elif "://" not in url:
        url = f"https://{url}"
    try:
        u = urlsplit(url)
        host, port = (u.hostname or "").lower(), u.port
    except ValueError:
        raise ValueError("This is not a clone URL.") from None
    if u.scheme not in ("http", "https") or not host:
        raise ValueError("Enter the clone URL, such as https://github.com/owner/repository.git")
    if u.password:
        raise ValueError("Take the password or token out of the URL and enter it under Token.")
    if "gitlab" in host or host.endswith("dev.azure.com"):
        raise ValueError("Only GitHub and Bitbucket are supported.")
    site = f"{u.scheme}://{host}" + (f":{port}" if port else "")
    parts = [unquote(p) for p in u.path.split("/") if p]

    def repo(owner: str, name: str) -> str:
        name = re.sub(r"\.git$", "", name)
        if not NAME.fullmatch(owner) or not NAME.fullmatch(name):
            raise ValueError("The owner or repository name in this URL has characters that are not allowed.")
        return f"{owner}/{name}"

    if host in ("github.com", "www.github.com", "bitbucket.org", "www.bitbucket.org"):
        if len(parts) < 2:
            raise ValueError("The URL must end with the owner and the repository, such as /owner/repository.git")
        return Address("github" if "github" in host else "bitbucket_cloud", repo(*parts[:2]))
    # Bitbucket Data Center: [/context]/scm/KEY/name.git, or the page [/context]/projects/KEY/repos/name
    for i, p in enumerate(parts):
        if p == "scm" and len(parts) >= i + 3:
            return Address("bitbucket_dc", repo(*parts[i + 1:i + 3]), "/".join([site, *parts[:i]]))
        if p in ("projects", "users") and len(parts) >= i + 4 and parts[i + 2] == "repos":
            return Address("bitbucket_dc", repo(("~" if p == "users" else "") + parts[i + 1], parts[i + 3]), "/".join([site, *parts[:i]]))
    if len(parts) != 2:
        raise ValueError("This does not look like a GitHub or Bitbucket clone URL. Copy it from the repository's Clone button, over HTTPS.")
    return Address("github", repo(*parts), f"https://api.{host}" if host.endswith(".ghe.com") else f"{site}/api/v3")


def clone_url(provider: str, repo: str, api_url: str = "") -> str:
    api = api_url.rstrip("/")
    if provider == "bitbucket_cloud":
        return f"https://bitbucket.org/{repo}.git"
    if provider == "bitbucket_dc":
        key, _, slug = repo.partition("/")
        return f"{api}/scm/{key.lower()}/{slug}.git"
    web = "https://github.com" if api in ("", "https://api.github.com") else re.sub(r"^https://api\.(.+\.ghe\.com)$", r"https://\1", re.sub(r"/api/v3$", "", api))
    return f"{web}/{repo}.git"
