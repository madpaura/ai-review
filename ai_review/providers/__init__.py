from . import address
from .base import MARK, PR, Event, Inline, Message, Provider, ProviderError, Silent
from .bitbucket_cloud import BitbucketCloud, is_ours
from .bitbucket_dc import BitbucketDC
from .github import GitHub

PROVIDERS: dict[str, type[Provider]] = {"github": GitHub, "bitbucket_cloud": BitbucketCloud, "bitbucket_dc": BitbucketDC}

__all__ = ["MARK", "PR", "PROVIDERS", "Event", "Inline", "Message", "Provider", "ProviderError", "Silent", "address", "is_ours", "connect"]


def connect(kind: str, repo: str, secrets: dict, api_url: str = "") -> Provider:
    return PROVIDERS[kind](repo, secrets, api_url)
