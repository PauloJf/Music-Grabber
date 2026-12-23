"""The composed Database: grab queue, Spotify playlists, ledger and library cache."""

from .apikeys import ApiKeysMixin
from .base import _DBBase
from .catalog_ids import CatalogIdsMixin
from .claims import ClaimsMixin
from .ledger import LedgerMixin
from .library import LibraryMixin
from .mirror import MirrorMixin
from .playlists import PlaylistsMixin
from .queue import QueueMixin
from .releases import ReleasesMixin
from .stats import StatsMixin
from .users import UsersMixin
from .wrapped import WrappedMixin


class Database(QueueMixin, PlaylistsMixin, LedgerMixin, LibraryMixin, MirrorMixin, UsersMixin, ApiKeysMixin,
               ReleasesMixin, StatsMixin, WrappedMixin, ClaimsMixin, CatalogIdsMixin, _DBBase):
    pass
