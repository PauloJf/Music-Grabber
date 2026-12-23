"""The open catalogue's three services, faked at the HTTP level: MusicBrainz, ListenBrainz and iTunes."""

from urllib.parse import urlparse

from music_grabber.itunes import Itunes
from music_grabber.listenbrainz import ListenBrainz
from music_grabber.musicbrainz import MusicBrainz
from music_grabber.open_catalog import OpenCatalog

DUA, TWIN, SIM = ("11111111-1111-4111-8111-111111111111", "22222222-2222-4222-8222-222222222222",
                  "33333333-3333-4333-8333-333333333333")
RG_NEW, RG_OLD, RG_LIVE = ("aaaaaaaa-0000-4000-8000-000000000001", "aaaaaaaa-0000-4000-8000-000000000002",
                           "aaaaaaaa-0000-4000-8000-000000000003")
REC, REC2, REC_SIM = ("bbbbbbbb-0000-4000-8000-000000000001", "bbbbbbbb-0000-4000-8000-000000000002",
                      "bbbbbbbb-0000-4000-8000-000000000003")


def credit(name="Dua Lipa", mbid=DUA):
    return [{"name": name, "joinphrase": "", "artist": {"id": mbid, "name": name}}]


def recording(rid=REC, title="Houdini", isrcs=("GBAHT2000001",), length=185000):
    return {"id": rid, "title": title, "length": length, "artist-credit": credit(), "isrcs": list(isrcs),
            "releases": [{"title": "Live Cut", "status": "Official", "date": "2019", "release-group":
                          {"id": RG_LIVE, "title": "Live Cut", "primary-type": "Album", "secondary-types": ["Live"]}},
                         {"title": "New Album", "status": "Official", "date": "2024-05-03", "release-group":
                          {"id": RG_NEW, "title": "New Album", "primary-type": "Album"}}]}


def song(tid=501, title="Houdini", artist="Dua Lipa", album="New Album", ms=185500, **over):
    return {"wrapperType": "track", "kind": "song", "trackId": tid, "artistId": 77, "collectionId": 88, "trackName": title,
            "artistName": artist, "collectionName": album, "trackTimeMillis": ms, "previewUrl": f"https://audio-ssl.itunes.apple.com/{tid}.m4a",
            "artworkUrl100": "https://is1-ssl.mzstatic.com/a/100x100bb.jpg", "trackNumber": 3, "discNumber": 1,
            "releaseDate": "2024-05-03T07:00:00Z", "primaryGenreName": "Pop", "trackExplicitness": "notExplicit", **over}


class Resp:
    def __init__(self, status=200, body=None):
        self.status_code, self._body, self.headers = status, body, {}

    def json(self):
        if self._body is None:
            raise ValueError("no JSON")
        return self._body


class FakeOpen:
    """``routes``: path -> body, or a function of the params, or a status. Unknown paths are 404. ``down`` names the
    services ("mb", "lb", "it") that answer 503/403."""

    def __init__(self, releases=None):
        self.calls, self.down = [], set()
        groups = releases or [
            {"id": RG_NEW, "title": "New Album", "primary-type": "Album", "first-release-date": "2024-05-03"},
            {"id": RG_OLD, "title": "Old Album", "primary-type": "Album", "first-release-date": "2017"},
            {"id": RG_LIVE, "title": "Live Cut", "primary-type": "Album", "secondary-types": ["Live"], "first-release-date": "2019"},
            {"id": "aaaaaaaa-0000-4000-8000-000000000009", "title": "Chat", "primary-type": "Album", "secondary-types": ["Interview"]}]
        self.routes = {
            "mb/url": lambda p: ({"relations": [{"artist": {"id": DUA, "name": "Dua Lipa"}}]}
                                 if p["resource"].endswith("/artist/7") else 404),
            "mb/artist": lambda p: {"artists": [{"id": DUA, "name": "Dua Lipa", "score": 100}] if "Dua" in p["query"] else
                                    [{"id": TWIN, "name": "Prince"}, {"id": SIM, "name": "Prince"}] if "Prince" in p["query"] else []},
            "mb/artist/056e4f3e-d505-4dad-8ec1-d04f521cbb56": {"id": "x", "name": "Daft Punk"},
            f"mb/artist/{DUA}": {"id": DUA, "name": "Dua Lipa"},
            "mb/release-group": lambda p: {"release-group-count": len(groups), "release-groups": groups if p.get("artist") else
                                           [{**g, "artist-credit": credit()} for g in groups]},
            "mb/recording": lambda p: {"recordings": [recording()] if "GBAHT2000001" in p["query"] or "Houdini" in p["query"] else []},
            f"mb/recording/{REC}": recording(),
            "mb/release": {"releases": [
                self._release("2024-05-03", 2), self._release("2024-06-01", 2), self._release("2024-05-01", 5)]},
            f"lb/1/lb-radio/artist/{DUA}": {DUA: [{"recording_mbid": REC, "similar_artist_name": "Dua Lipa", "total_listen_count": 9}],
                                            SIM: [{"recording_mbid": REC2, "similar_artist_name": "Dojja", "total_listen_count": 1},
                                                  {"recording_mbid": REC_SIM, "similar_artist_name": "Dojja", "total_listen_count": 500}]},
            f"lb/1/popularity/top-recordings-for-artist/{DUA}": [
                {"recording_mbid": REC, "recording_name": "Houdini", "artist_name": "Dua Lipa", "artist_mbids": [DUA], "length": 185000,
                 "release_name": "New Album"}],
            "lb/1/metadata/recording/": {REC_SIM: {"artist": {"name": "Dojja", "artists": [{"artist_mbid": SIM}]},
                                                   "recording": {"name": "Hit", "length": 1000}, "release": {"name": "R", "year": 2020}}},
            "it/search": lambda p: {"results": [song()] if p["entity"] == "song" and "houdini" in p["term"].lower() else []},
            "it/lookup": lambda p: {"results": [{"wrapperType": "collection", "collectionId": 88, "artistId": 77, "artistName": "Dua Lipa",
                                                 "collectionName": "Houdini - Single", "trackCount": 1, "releaseDate": "2023-11-09T00:00:00Z"},
                                                song(collectionName="Houdini - Single")]
                                    if str(p["id"]) == "88" else [song()] if str(p["id"]) == "501" else []},
        }

    @staticmethod
    def _release(date, n):
        return {"title": "New Album", "date": date, "status": "Official", "artist-credit": credit(),
                "release-group": {"id": RG_NEW, "title": "New Album", "primary-type": "Album", "first-release-date": "2024-05-03"},
                "media": [{"position": 1, "track-count": n, "tracks": [
                    {"id": f"t{i}", "position": i, "title": f"T{i} {date}", "length": 1000,
                     "recording": {"id": REC, "isrcs": ["GBAHT2000001"]}} for i in range(1, n + 1)]}]}

    def _answer(self, service, url, params):
        path = f"{service}/" + urlparse(url).path.removeprefix("/ws/2/").lstrip("/")
        self.calls.append((path, dict(params or {})))
        if service in self.down:
            return Resp(403 if service == "it" else 503, {})
        got = self.routes.get(path, 404)
        got = got(params or {}) if callable(got) else got
        return Resp(got, {}) if isinstance(got, int) else Resp(200, got)

    def catalog(self) -> OpenCatalog:
        def get(service):
            return lambda url, params=None, **kw: self._answer(service, url, params)
        return OpenCatalog(MusicBrainz(get=get("mb"), sleep=lambda s: None),
                           ListenBrainz(get=get("lb"), post=lambda url, json=None, **kw: self._answer("lb", url, json), sleep=lambda s: None),
                           Itunes(get=get("it")))


def no_limits(monkeypatch):
    """The services' rate limits, out of the way."""
    from music_grabber import itunes, listenbrainz, musicbrainz
    for m in (itunes, listenbrainz, musicbrainz):
        monkeypatch.setattr(m.limiter, "acquire", lambda: None)
        monkeypatch.setattr(m.limiter, "try_acquire", lambda: True)
